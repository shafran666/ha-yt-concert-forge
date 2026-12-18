import ast,re
from pathlib import Path
S=(Path(__file__).resolve().parents[1]/'yt_concert_forge/server.py').read_text()
def functions():
 t=ast.parse(S);names=('normalize_video_chapters','chapter_source_quality')
 ns={'re':re}
 for n in t.body:
  if isinstance(n,ast.FunctionDef) and n.name in names:
   exec(compile(ast.Module(body=[n],type_ignores=[]),'<test>','exec'),ns)
 return ns
def test_split_three_embedded_video_chapters():
 f=functions()['normalize_video_chapters']
 x=[{'start':0,'title':'Track 01'}, {'start':2070,'title':'Track 02 / 37:24 Track 03 / 38:17 Track 04'}, {'start':2319,'title':'Track 05'}]
 y=f(x,4000)
 assert [r['start'] for r in y]==[0,2070,2244,2297,2319],y
 assert [r['title'] for r in y]==['Track 01','Track 02','Track 03','Track 04','Track 05'],y
def test_preserve_good_video_chapters_and_ignore_duration():
 f=functions()['normalize_video_chapters']
 x=[{'start':0,'title':'Track 01 (4:14)'},{'start':300,'title':'Track 02'}]
 assert f(x,1000)==x
def test_reject_out_of_bounds_embedded_timestamp():
 f=functions()['normalize_video_chapters']
 x=[{'start':100,'title':'Track 01 / 10:00 Track 02'},{'start':300,'title':'Track 03'}]
 assert f(x,1000)==x
def test_source_quality():
 q=functions()['chapter_source_quality']
 assert q([{'start':0,'title':'A'},{'start':20,'title':'B'}],100)==2
 assert q([{'start':20,'title':'A'},{'start':10,'title':'B'}],100)==-1
