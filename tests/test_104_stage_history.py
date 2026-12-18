import ast
from pathlib import Path
R=Path(__file__).resolve().parents[1]
S=(R/'yt_concert_forge/server.py').read_text(); H=(R/'yt_concert_forge/index.html').read_text()
def helper():
 fn=next(n for n in ast.parse(S).body if isinstance(n,ast.FunctionDef) and n.name=='ytdl104_record_stages')
 ns={};exec(compile(ast.Module(body=[fn],type_ignores=[]),'<test>','exec'),ns)
 return ns['ytdl104_record_stages']
def test_stage_sequence_persists_short_transitions():
 jobs=[{'state':'queued','message':'Queued'}];f=helper()
 for state,msg in [('queued','Queued'),('downloading','Downloading video'),('downloading','Merging video and audio'),('processing','Embedding chapters'),('completed','Completed')]:
  jobs[0].update(state=state,message=msg);f(jobs,'2026-11-28T18:00:00Z')
 assert [x['stage'] for x in jobs[0]['stage_history']]==['Queued','Downloading','Merging','Processing','Completed']
def test_no_invented_merging():
 jobs=[{'state':'downloading','message':'Downloading video'}];f=helper();f(jobs,'now')
 jobs[0].update(state='completed',message='Completed');f(jobs,'later')
 assert [x['stage'] for x in jobs[0]['stage_history']]==['Downloading','Completed']
def test_deduplicates_repeated_saves():
 jobs=[{'state':'downloading','message':'Downloading video'}];f=helper()
 for i in range(100):f(jobs,str(i))
 assert len(jobs[0]['stage_history'])==1
def test_ui_and_save_wiring():
 assert 'YTDL104_STAGE_HISTORY_UI' in H
 assert 'ytdl104_record_stages(JOBS,now())' in S
