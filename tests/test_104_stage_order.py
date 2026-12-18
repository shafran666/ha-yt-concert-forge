import ast
from pathlib import Path
S=(Path(__file__).resolve().parents[1]/'yt_concert_forge/server.py').read_text()
def helper():
 fn=next(n for n in ast.parse(S).body if isinstance(n,ast.FunctionDef) and n.name=='ytdl104_record_stages')
 ns={};exec(compile(ast.Module(body=[fn],type_ignores=[]),'<test>','exec'),ns)
 return ns['ytdl104_record_stages']
def test_no_processing_before_download():
 f=helper();j=[{'state':'queued','message':'Queued'}]
 for st,msg in [('queued','Queued'),('processing','Preparing'),('downloading','Starting download'),('downloading','Merging video and audio'),('processing','Embedding chapters'),('completed','Completed')]:
  j[0].update(state=st,message=msg);f(j,'now')
 assert [x['stage'] for x in j[0]['stage_history']]==['Queued','Downloading','Merging','Processing','Completed']
def test_no_fabricated_merging():
 f=helper();j=[{'state':'downloading','message':'Starting download'}]
 f(j,'now');j[0].update(state='completed',message='Completed');f(j,'later')
 assert [x['stage'] for x in j[0]['stage_history']]==['Downloading','Completed']
