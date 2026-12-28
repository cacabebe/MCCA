"""Regression tests using the real Maa recognizer and a disconnected mock controller.

Run: python/python.exe tests/verify_pipeline.py
Requires the local diagnostic dependencies in debug/tools (maafw 5.0.5, Pillow).
No ADB connection, emulator input, or game resources are used by these tests.
"""
import os,sys,json,pathlib,time,traceback
ROOT=pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'debug/tools'))
os.environ['MAAFW_BINARY_PATH']=str(ROOT/'runtimes/win-x64/native')
sys.stdout.reconfigure(encoding='utf-8')
import numpy as np
from PIL import Image
from maa.controller import CustomController
from maa.resource import Resource
from maa.tasker import Tasker
from maa.custom_action import CustomAction
from maa.toolkit import Toolkit

def fixture(name):
    return np.array(Image.open(ROOT/'tests/fixtures'/f'{name}.png').convert('RGB'))[:,:,::-1].copy()

class Screen(CustomController):
    def __init__(self):
        self.reset()
        super().__init__()
    def reset(self,count=10,low=False):
        self.count=count; self.low=low; self.started=[]; self.closed=False; self.home_mode=False
        self.frames = []
        self.frame_index = 0
        self.unexpected = []
    def connect(self): return True
    def request_uuid(self): return 'offline-regression'
    def get_features(self): return 0
    def screencap(self):
        if self.frames:
            sample = self.frames[self.frame_index][0]
            return fixture(sample) if isinstance(sample, str) else sample.copy()
        if self.home_mode: return fixture('home' if self.closed else 'promo')
        return fixture(f'fuel-low-{self.count}' if self.low else f'sweep-{self.count}')
    def click(self,x,y):
        if self.frames:
            _, target = self.frames[self.frame_index]
            if isinstance(target, tuple) and len(target) == 4:
                valid = target[0] <= x <= target[2] and target[1] <= y <= target[3]
            else:
                valid = isinstance(target, tuple) and abs(target[0]-x) <= 8 and abs(target[1]-y) <= 8
            if not valid:
                self.unexpected.append((self.frame_index, target, x, y))
                return False
            self.frame_index += 1
            return True
        if self.home_mode:
            assert 1105<=x<=1130 and 132<=y<=160, f'Unexpected home click {(x,y)}'
            self.closed=True
            return True
        if 238 <= x <= 260 and 548 <= y <= 578: self.count=max(1,self.count-1)
        elif 536 <= x <= 563 and 548 <= y <= 578: self.count=min(10,self.count+1)
        elif 940 <= x <= 1080 and 530 <= y <= 590: self.started.append(self.count)
        elif 630 <= x <= 650 and 70 <= y <= 90: self.closed=True
        else: raise AssertionError(f'Unexpected click {(x,y)}')
        return True

    def swipe(self, x1, y1, x2, y2, duration):
        target = self.frames[self.frame_index][1]
        if (target == 'left' and x1-x2 > 700) or (target == 'right' and x2-x1 > 700):
            self.frame_index += 1
            return True
        self.unexpected.append((self.frame_index, target, x1, y1, x2, y2))
        return False


def verify_weekly_map(ctx, fast):
    steps = [('weekly/turn2', (342, 270)), ('weekly/turn3', (514, 301)),
             ('weekly/turn4', (690, 231))]
    retreat = ('weekly/retreat', (476, 450))
    finish = ('combat', None)
    def replay(entry, frames, success=True):
        ctrl.reset()
        ctrl.frames = frames
        override = dict(fast)
        for name in ('ActivityExploration_第五关Step_4_重试', '周购_入口返回一次'):
            override[name] = {**fast[name], 'timeout': 350}
        end = 'ActivityExploration_Combating3'
        override[end] = {**fast[end], 'next': []}
        result = ctx.run_task(entry, override)
        assert not ctrl.unexpected, (entry, ctrl.unexpected)
        assert bool(result and result.status.succeeded) == success, (entry, ctrl.frame_index)
        assert ctrl.frame_index == len(frames)-1, (entry, ctrl.frame_index)

    for i, (sample, _) in enumerate(steps):
        for j in range(3):
            hit = ctx.run_recognition(f'ActivityExploration_第五关Step_{3+j}', fixture(sample))
            assert hit and hit.hit == (i == j), (sample, j)
    assert not ctx.run_recognition('ActivityExploration_第五关Step_3', fixture('weekly/turn1')).hit
    replay('WeekInstance', steps + [finish])
    replay('WeekInstance', [('weekly/turn3-alt', (514, 301)), steps[2], finish])
    replay('WeekInstance', [steps[0], steps[0], steps[1], steps[2], steps[2], finish])
    replay('WeekInstance', [retreat, steps[1], steps[1], steps[2], finish])
    replay('WeekInstance', [steps[1], steps[1], (steps[1][0], None)], False)
    for sample in ('weekly/retreat', 'weekly/turn3'):
        replay('周购_入口', [(sample, None)])
    # Even with the map label obscured, the back arrow can be clicked only once.
    unknown = fixture('weekly/turn3')
    unknown[650:696, 92:204] = 0
    replay('周购_入口', [(unknown, (14, 10, 140, 82)), (unknown, None)], False)
    print('PASS: Zeus map positions, missed move, bounded retries and shop battle guards', flush=True)


def verify_weekly_shop(ctx, fast):
    # Simulate reordering after stock runs out. Move the name and price together.
    gray = fixture('shop-gray-start')
    moved = gray.copy()
    moved[510:611, 257:453] = gray[270:371, 689:885]
    moved[270:371, 689:885] = 0
    no_price = moved.copy()
    no_price[575:611, 257:453] = 0
    no_max = fixture('shop-ticket')
    no_max[413:445, 965:1039] = 0
    # Simulate the in-stock layout with two blueprints and a limited offer on the left.
    restocked = fixture('shop-trade')
    restocked[270:371, 257:453] = gray[510:611, 473:669]
    restocked[510:611, 257:453] = gray[510:611, 473:669]
    restocked[510:611, 473:669] = fixture('shop-rare-end')[270:371, 827:1023]
    restocked[514:537, 522:620] = gray[514:537, 522:620]
    unlimited = restocked.copy()
    unlimited[514:537, 522:620] = 0
    gray_ticket = (293, 229, 419, 270)
    # The first two clicks have no effect. Only the third activates the gray tab.
    missed = [('shop-trade', (944, 106))] * 3
    cases = [
        ('周购_异星灰域', '周购_灰域首屏', missed + [
            ('shop-gray-end', 'right'), ('shop-gray-end', 'right'), ('shop-gray-start', None),
        ]),
        ('周购_罕见星尘区', '周购_前往军演', [
            ('shop-gray-end', (350, 106)), ('shop-gray-end', (350, 106)),
            ('shop-trade', 'right'), ('shop-trade', 'left'), ('shop-trade', 'left'),
            ('shop-rare-end', None),
        ]),
        ('周购_灰域查找进化之息', '周购_罕见星尘区列表', [
            ('shop-gray-start', 'left'), ('shop-gray-start', 'left'),
            ('shop-gray-end', (652, 230, 765, 270)), ('shop-gray-end', None),
        ]),
        ('周购_灰域传说券列表', '周购_灰域罕见券列表', [
            ('shop-gray', gray_ticket), ('shop-ticket', (1001, 429)),
            ('shop-ticket-max', (879, 537)), ('shop-reward', (638, 647)),
            ('shop-gray', None),
        ]),
        ('周购_灰域罕见券列表', '周购_灰域蓝图列表', [
            (moved, (290, 470, 420, 510)), (moved, None),
        ]),
        ('周购_灰域罕见券列表', '周购_灰域蓝图列表', [(no_price, None)]),
        ('周购_军演传说券列表', '周购_军演蓝图列表', [
            ('shop-arena', (290, 260, 410, 295)), ('shop-arena', None),
        ]),
        ('周购_军演商品归左', '周购_军演首屏', [
            ('shop-arena', 'right'), ('shop-arena-overlay', None),
        ]),
        ('周购_罕见首屏', '周购_前往军演', [
            (restocked, (310, 470, 401, 510)), (restocked, (310, 230, 401, 270)),
            (restocked, (526, 470, 616, 510)), ('shop-micro-limited', (1001, 429)),
            ('shop-micro-limited', (879, 537)), ('shop-reward', (638, 647)), (restocked, None),
        ]),
        ('周购_罕见限量微晶列表', '周购_前往军演', [(unlimited, None)]),
        # Even another item on the shopping list must not pass the wrong dialog.
        ('周购_灰域传说券列表', '周购_灰域罕见券列表', [
            ('shop-gray', gray_ticket), ('shop-blueprint', (1027, 145)), ('shop-gray', None),
        ]),
        ('周购_核对传说券', None, [(no_max, (1027, 145)), ('shop-gray', None)]),
        ('周购_核对蓝图', None, [
            ('shop-blueprint', (879, 537)), ('shop-reward', (638, 647)),
            ('shop-gray', None),
        ]),
        ('周购_核对蓝图', None, [
            ('shop-blueprint', (879, 537)), ('winter-chaos/insufficient', (476, 450)),
            ('shop-blueprint', (1027, 145)), ('shop-gray', None),
        ]),
        # An unchanged dialog after submitting may be closed, never submitted twice.
        ('周购_核对蓝图', None, [
            ('shop-blueprint', (879, 537)), ('shop-blueprint', (1027, 145)), ('shop-gray', None),
        ]),
        ('周购_罕见下排蓝图列表', '周购_前往军演', [('shop-rare-sold', None)]),
        ('周购_核对微晶', None, [
            ('shop-micro-limited', (1001, 429)), ('shop-micro-limited', (879, 537)),
            ('shop-reward', (638, 647)), ('shop-rare-sold', None),
        ]),
        ('周购_核对微晶', None, [
            ('shop-micro-unlimited', (1027, 145)), ('shop-rare-sold', None),
        ]),
    ]
    for entry, end, frames in cases:
        ctrl.reset()
        ctrl.frames = frames
        override = dict(fast)
        override['周购_购买'] = {**fast['周购_购买'], 'timeout': 400}
        if end is not None:
            override[end] = {**fast[end], 'action': 'DoNothing', 'next': []}
        result = ctx.run_task(entry, override)
        assert not ctrl.unexpected, (entry, ctrl.unexpected)
        assert result and result.status.succeeded and ctrl.frame_index == len(frames)-1, (entry, ctrl.frame_index)
    ctrl.reset()
    ctrl.frames = missed + [('shop-trade', None)]
    override = dict(fast)
    last = '周购_再次重选异星灰域'
    override[last] = {**fast[last], 'timeout': 250}
    result = ctx.run_task('周购_异星灰域', override)
    assert not (result and result.status.succeeded) and ctrl.frame_index == 3 and not ctrl.unexpected
    print('PASS: weekly shop retries, reordered items, price and dialog checks, batches, single items, sold-out and unlimited offers', flush=True)


def verify_event_without_bonus_switch(ctx, fast):
    sample = 'event-sweep-without-bonus-switch'
    ctrl.reset()
    ctrl.frames = [(sample, (838, 590)), (sample, None)]
    override = dict(fast)
    open_sweep = '当期活动_打开扫荡'
    override[open_sweep] = {**fast[open_sweep], 'target': [838, 590, 1, 1], 'next': []}
    result = ctx.run_task('当期活动_扫荡可用', override)
    assert result and result.status.succeeded and ctrl.frame_index == 1 and not ctrl.unexpected
    print('PASS: event sweep opens when the bonus switch cannot be recognized', flush=True)


all_nodes={}
for p in (ROOT/'resource/base/pipeline').glob('*.json'):
    data=json.loads(p.read_text(encoding='utf-8-sig'))
    assert not (all_nodes.keys() & data.keys()), f'duplicate node in {p}'
    all_nodes.update(data)
interface=json.loads((ROOT/'interface.json').read_text(encoding='utf-8-sig'))
for name,node in all_nodes.items():
    roi=node.get('roi')
    if isinstance(roi,list) and len(roi)==4 and all(isinstance(n,int) for n in roi):
        x,y,w,h=roi
        assert x>=0 and y>=0 and w>=0 and h>=0 and x+w<=1280 and y+h<=720, (name,roi)
    for key in ('roi', 'target'):
        ref = node.get(key)
        if isinstance(ref, str):
            assert ref in all_nodes, f'{name}.{key}: missing {ref}'
    for key in ('next','on_error','interrupt'):
        refs=node.get(key,[]); refs=[refs] if isinstance(refs,str) else refs
        for ref in refs: assert ref in all_nodes, f'{name}.{key}: missing {ref}'
active_options={name for task in interface['task'] for name in task.get('option',[])}
for option in active_options:
    group=interface['option'][option]
    for case in group['cases']:
        for name,node in case.get('pipeline_override',{}).items():
            assert name in all_nodes, f'option creates undefined node: {name}'
            for key in ('next','on_error','interrupt'):
                refs=node.get(key,[]); refs=[refs] if isinstance(refs,str) else refs
                for ref in refs: assert ref in all_nodes, f'option references missing node: {ref}'
print('PASS: pipeline and option references')

Toolkit.init_option(str(ROOT/'debug/offline-tests'),{'logging':True,'stdout_level':0})
res=Resource(); res.use_cpu()
assert res.post_bundle(str(ROOT/'resource/base')).wait().succeeded
ctrl=Screen(); assert ctrl.post_connection().wait().succeeded
tasker=Tasker(); tasker.bind(res,ctrl)

class Verify(CustomAction):
    failure=None
    def run(self,ctx,argv):
        try:
            cases=[
                ('fuel-low-1','检查燃料-红',True),
                ('fuel-low-1','检查燃料-白',False),
                ('fuel-low-1','检查燃料-红（次数为1）',True),
                ('fuel-low-2','检查燃料-红（次数为1）',False),
                ('sweep-6','检查燃料-白',True),
                ('sweep-7','检查燃料-红',True),
                ('sweep-10','扫荡_达到次数上限',True),
                ('sweep-9','扫荡_达到次数上限',False),
                ('fuel-supply','使用10燃料',True),
                ('fuel-item','使用10燃料2',True),
                ('promo','子任务_关闭星贸凭证',True),
                ('home','子任务_关闭星贸凭证',False),
                ('idle','子任务_退出待机',True),
                ('home','子任务_退出待机',False),
                ('arena-empty','模拟军演_免费次数用尽',True),
                ('arena-empty','模拟军演_刷新次数用尽',False),
            ]
            for node in ('模拟军演_二级入口', '周购_镜像竞技'):
                cases.extend([
                    ('arena-menu-left', node, True),
                    ('arena-menu-center', node, True),
                    ('arena-empty', node, False),
                ])
            for i in range(1,4):
                cases.extend([('combat',f'ActivityExploration_CombatEnd{i}',False),('victory',f'ActivityExploration_CombatEnd{i}',True)])
            cases.extend([
                ('main-victory','主线_胜利',True),
                ('main-new-character','主线_获得角色',True),
                ('main-chapter-complete','主线_章节完成',True),
                ('main-story','主线_跳过剧情',True),
                ('main-skip-confirm','主线_跳过确认',True),
                ('main-new','主线_新关卡',True),
                ('main-hard-list','主线_新关卡',True),
                ('main-hard-four-stages','主线_新关卡',True),
                ('main-stage','主线_开始战斗',True),
                ('main-team','主线_开始行动',True),
                ('fuel-supply','主线_燃料不足',True),
            ])
            for name,node in all_nodes.items():
                if name.startswith('主线_') and node.get('recognition'):
                    cases.append(('main-combat',name,False))
            for image in ('main-victory','main-story','main-skip-confirm','main-new','main-stage','main-team','fuel-supply','home'):
                cases.append((image,'主线_获得角色',False))
            for image,node,expected in cases:
                result=ctx.run_recognition(node,fixture(image))
                assert result is not None and result.hit == expected, (image,node,expected)
            print(f'PASS: {len(cases)} visual recognition regressions',flush=True)
            # Remove animation delays only. Recognition and actions remain real pipeline code.
            fast={name:{'pre_delay':0,'post_delay':0,'pre_wait_freezes':0,'post_wait_freezes':0,'rate_limit':0,'timeout':3000} for name in all_nodes}
            fast['开始战斗']={'next':[],'pre_wait_freezes':0,'post_delay':0}
            fast['进入首页']={'next':[]}
            for index,case in enumerate(interface['option']['手动次数']['cases']):
                ctrl.reset(count=10)
                override={k:dict(v) for k,v in fast.items()}
                override['自选扫荡次数'].update(enabled=True)
                for n in range(1,11): override[f'自选-次数{n}'].update(enabled=False)
                for k,v in case['pipeline_override'].items(): override[k].update(v)
                result=ctx.run_task('自选扫荡次数',override)
                assert result and result.status.succeeded and ctrl.started==[index+1], (index+1,ctrl.started)
            print('PASS: all 10 manual counts, including reset from previous count 10',flush=True)
            ctrl.reset(count=10)
            result=ctx.run_task('扫荡次数选择',fast)
            assert result and result.status.succeeded and ctrl.started==[6], ctrl.started
            print('PASS: natural fuel reduces 10 to affordable 6',flush=True)
            ctrl.reset(count=1,low=True)
            result=ctx.run_task('扫荡次数选择',fast)
            assert result and result.status.succeeded and not ctrl.started and ctrl.closed
            print('PASS: insufficient fuel exits without starting a sweep',flush=True)
            ctrl.reset(); ctrl.home_mode=True
            # Use a fresh child context, restoring the real home navigation after the sweep tests.
            navigation={name:{'pre_delay':0,'post_delay':0,'pre_wait_freezes':0,'post_wait_freezes':0,'rate_limit':0,'timeout':3000} for name in all_nodes}
            navigation['进入首页'].update(all_nodes['进入首页'])
            result=ctx.run_task('进入首页',navigation)
            assert result and result.status.succeeded and ctrl.closed
            print('PASS: promo closes before home is accepted; no extra home click',flush=True)
            verify_weekly_map(ctx, fast)
            verify_weekly_shop(ctx, fast)
            verify_event_without_bonus_switch(ctx, fast)
            return True
        except Exception:
            self.failure=traceback.format_exc(); print(self.failure,flush=True); return False

verify=Verify(); res.register_custom_action('Verify',verify)
job=tasker.post_task('__verify',{'__verify':{'action':'Custom','custom_action':'Verify'}})
started=time.monotonic()
while not job.done and time.monotonic()-started<120: time.sleep(.1)
if not job.done: tasker.post_stop().wait(); raise RuntimeError('Regression test timed out')
assert not verify.failure and job.succeeded
print('All regression tests passed.')
