import json, os, re, signal, subprocess, threading, time, uuid
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo
from pathlib import Path
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit, unquote
import yt_dlp

VERSION="1.0.15"; ROOT=Path('/data'); ROOT.mkdir(exist_ok=True)
OPTIONS=json.loads((ROOT/'options.json').read_text()) if (ROOT/'options.json').exists() else {}
DEFAULT=Path(OPTIONS.get('download_directory','/media/downloads'))
DB=ROOT/'jobs.json'; PREF=ROOT/'preferences.json'; UI=Path('/app/index.html'); TZ=ZoneInfo(os.environ.get('TZ','UTC'))
LOCK=threading.RLock(); JOBS=[]; ACTIVE={}; METADATA={}; FORMAT_DETAILS={}; SEARCH={}; MAX_JOBS=500
RUNNING={'downloading','processing','cancelling'}
QUEUE_STATES={'queued','scheduled','retry_wait'}
def now(): return datetime.now(timezone.utc).isoformat()
# YTDL104_STAGE_HISTORY
# Stage history records observed worker states/messages; never fabricates a merge.
def ytdl104_record_stages(jobs, timestamp):
    for job in jobs:
        state=str(job.get('state') or '')
        msg=str(job.get('message') or '').lower()
        stage=None
        history=job.setdefault('stage_history',[])
        started=any(e.get('stage')=='Downloading' for e in history)
        if state=='downloading' and not started:
            stage='Downloading'
        elif started and ('merging' in msg or 'remux' in msg):
            stage='Merging'
        elif started and ('embedding' in msg or 'postprocess' in msg or 'chapters' in msg):
            stage='Processing'
        elif state=='downloading':
            stage='Downloading'
        elif state=='processing':
            stage='Processing' if started else None
        elif state=='completed':
            stage='Completed'
        elif state in ('failed','cancelled','interrupted','already_exists'):
            stage=state.replace('_',' ').title()
        elif state in ('queued','scheduled','retry_wait'):
            stage=state.replace('_',' ').title()
        if not stage:continue
        if history and history[-1].get('stage')==stage:continue
        history.append({'stage':stage,'at':timestamp})
        if len(history)>40:del history[:-40]

def save():
    ytdl104_record_stages(JOBS,now())
    with LOCK:
        temp=DB.with_suffix('.tmp')
        with temp.open('w', encoding='utf-8') as stream:
            json.dump(JOBS[-MAX_JOBS:],stream,ensure_ascii=False,indent=2)
            stream.flush()
            os.fsync(stream.fileno())
        temp.replace(DB)
        fd=os.open(DB.parent,os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)
try:
    JOBS=json.loads(DB.read_text()) if DB.exists() else []
    for j in JOBS:
        if j.get('state') in RUNNING:
            j.update(state='retry_wait',message='Interrupted by restart',next_retry=(datetime.now(timezone.utc)+timedelta(minutes=5)).isoformat())
    for i,j in enumerate(JOBS): j.setdefault('queue_rank',i)
    save()
except Exception as exc: print('History load error:',exc,flush=True); JOBS=[]
def valid_url(url):
    """Accept only HTTPS links to known YouTube video URL hosts."""
    try:
        if not isinstance(url, str) or len(url) > 2048:
            return False
        parsed = urlsplit(url)
        if parsed.scheme != 'https' or parsed.username or parsed.password:
            return False
        if parsed.port not in (None, 443):
            return False
        host = (parsed.hostname or '').lower().rstrip('.')
        if host not in {'youtube.com', 'www.youtube.com', 'm.youtube.com', 'music.youtube.com', 'youtu.be', 'www.youtu.be', 'youtube-nocookie.com', 'www.youtube-nocookie.com'}:
            return False
        path = parsed.path or ''
        if host.endswith('youtu.be'):
            return bool(path.strip('/'))
        if path in ('/watch', '/live'):
            return path == '/watch' and bool(__import__('urllib.parse', fromlist=['parse_qs']).parse_qs(parsed.query).get('v'))
        if path.startswith(('/shorts/', '/live/', '/embed/')):
            return bool(path.split('/')[2])
        return False
    except (TypeError, ValueError):
        return False

def close_brackets(text):
    stack=[]; pairs={'(':')','[':']','{':'}'}
    for ch in text:
        if ch in pairs: stack.append(pairs[ch])
        elif stack and ch==stack[-1]: stack.pop()
    return text+''.join(reversed(stack))

def clean_name(s):
    s=re.sub(r'[<>:"/\\|?*\x00-\x1f]',' ',str(s)); s=re.sub(r'\s+',' ',s).strip(' .')
    if not s or s in ('.','..'): raise ValueError('Invalid Save as name')
    return s[:160].rstrip(' .')
def allowed_dir(path):
    base=Path('/media').resolve(strict=True)
    raw=Path(str(path))
    if not raw.is_absolute(): raise ValueError('Absolute /media path required')
    target=raw.resolve(strict=False)
    if target==base or base not in target.parents: raise ValueError('Choose a folder under /media')
    # Existing symlinks are resolved by Path.resolve; never follow outside /media.
    return target
def _chapter_rows_base(text,duration):
    # YTDL106_TITLE_FIRST_CHAPTERS
    normalized=[]
    title_last=re.compile(r'^\s*(.{2,120}?)\s*[:\-–—|]\s*((?:\d{1,2}:)?\d{1,2}:\d{2})\s*$')
    for raw_line in (text or '').splitlines():
        match=title_last.fullmatch(raw_line)
        if match:
            label,stamp=match.groups()
            normalized.append(stamp+' '+label.strip())
        else:
            normalized.append(raw_line)
    text='\n'.join(normalized)
    # YTDL_MULTI_TIMESTAMPS_PER_LINE
    timestamp_token=re.compile(r'(?<!\d)(?:(?:\d{1,2}):)?\d{1,2}:\d{2}(?!\d)')
    expanded=[]
    for raw_line in (text or '').splitlines():
        tokens=list(timestamp_token.finditer(raw_line))
        if len(tokens)<2:
            expanded.append(raw_line)
            continue
        # A line beginning with a timestamp contains several chapters.
        # Split at each later timestamp; slash separators belong to the preceding title.
        if tokens[0].start()==len(raw_line)-len(raw_line.lstrip()):
            for index,match in enumerate(tokens):
                end=tokens[index+1].start() if index+1<len(tokens) else len(raw_line)
                piece=raw_line[match.start():end].strip().rstrip(' /|,;')
                if piece:expanded.append(piece)
        else:
            expanded.append(raw_line)
    text='\n'.join(expanded)
    result=[]
    for line in (text or '').splitlines():
        m=re.search(r'(?<!\d)(?:(\d{1,2}):)?(\d{1,2}):(\d{2})(?!\d)\s*[-–—:.)|]*\s*(.{2,120})',line)
        if not m: continue
        h,minutes,seconds,title=m.groups(); sec=int(h or 0)*3600+int(minutes)*60+int(seconds)
        title=title.strip(' -–—:.)|\t')
        if title and (not duration or sec<duration) and (not result or sec>result[-1]['start']): result.append({'start':sec,'title':close_brackets(title)})
    return result if len(result)>=3 else []
# YTDL109_PARENTHESIZED_CHAPTERS
def chapter_rows(text,duration):
    import re
    import unicodedata
    text=unicodedata.normalize('NFKC',text or '')
    text=re.sub(r'[\u200b\u200c\u200d\ufeff]','',text).replace('\r\n','\n')
    text=re.sub(r'\r[ \t]+(?=\d+:)',' ',text).replace('\r','\n')
    text=text.replace('\t',' ').replace('**','').replace('__','')
    stamp=r'(?:\d{1,3}\s*:\s*\d{1,2}\s*:\s*\d{1,2}|\d{1,4}\s*:\s*\d{1,2})(?:[.,]\d{1,3})?'
    unit=r'(?:\d+\s*h\s*)?\d+\s*m(?:\s*\d+\s*s)?|\d+\s*s'
    dot=r'\d{1,3}\.\d{2}(?:\.\d{2})?'
    token=r'(?:'+stamp+'|'+unit+'|'+dot+')'
    rx=re.compile(r'(?<![\d:])(?:'+token+r')(?![\d:])',re.I)
    def sec(v):
        v=re.sub(r'\s+','',v.lower())
        if re.search('[hms]',v):
            return sum(int(n)*{'h':3600,'m':60,'s':1}[u] for n,u in re.findall(r'(\d+)([hms])',v))
        if ':' in v: v=re.split(r'[.,]',v)[0]; a=list(map(int,v.split(':')))
        else: a=list(map(int,v.split('.')))
        if len(a) not in (2,3) or a[-1]>=60 or (len(a)==3 and a[-2]>=60): return None
        return sum(x*60**i for i,x in enumerate(reversed(a)))
    def clean(v):
        return v.strip(' \t-–—:|/;,.>→@')
    def unwrap(v):
        v=v.strip()
        if len(v)>1 and {'(':')','[':']','{':'}','<':'>'}.get(v[0])==v[-1]: return v[1:-1].strip()
        return v
    lines=[re.sub(r'^\s*[•●▶►*🎵🎸🔥]+\s*','',x).strip() for x in text.splitlines() if x.strip()]
    joined=[]; i=0
    while i<len(lines):
        a=lines[i]
        if i+1<len(lines):
            b=lines[i+1]
            if (rx.fullmatch(unwrap(a)) and not rx.search(b)) or (not rx.search(a) and rx.fullmatch(unwrap(b))):
                joined.append(a+' '+b); i+=2; continue
        joined.append(a); i+=1
    rows=[]
    for line in joined:
        # Split explicit separators before another complete timestamp or numbered entry.
        chunks=re.split(r'\s*[/|;,]\s*(?=(?:[\[(<{]?'+token+r'|\d{1,3}[.)]?\s+\D))',line,flags=re.I)
        # Also support title-last pairs separated by explicit delimiters.
        if len(chunks)==1 and len(rx.findall(line))>1:
            trial=re.split(r'\s+[/|;]\s+',line)
            if len(trial)>1 and all(rx.search(t) for t in trial): chunks=trial
        for chunk in chunks:
            chunk=chunk.strip()
            # Recognize a leading list index without confusing a timestamp.
            numbered=re.match(r'^\s*(?:#?\d{1,3}[.)]|\[\d{1,3}\]|\(\d{1,3}\)|#\d{1,3}|[IVXLCDM]+\.)\s+',chunk)
            if numbered: chunk=chunk[numbered.end():]
            hits=list(rx.finditer(chunk))
            if not hits: continue
            first=hits[0]; prefix=chunk[:first.start()].strip(); tail=chunk[first.end():].strip()
            leading=not prefix or prefix in ('(','[','{','<','@')
            if leading:
                # A contiguous range supplies only its start.
                end=first.end()
                if len(hits)>1 and re.fullmatch(r'\s*[-–—→]\s*',chunk[end:hits[1].start()]): end=hits[1].end()
                remaining=chunk[end:].lstrip(')]}> ')
                # Split multiple forward pairs, but not bracketed durations.
                extra=[m for m in rx.finditer(remaining) if m.start()>0 and not remaining[:m.start()].rstrip().endswith(('(','[','{','Duration:','Length:'))]
                if extra and not re.search(r'(?i)\b(?:duration|length)\b',remaining):
                    starts=[(first.group(),0,0)]+[(m.group(),m.start(),m.end()) for m in extra]
                    for j,(v,a,b) in enumerate(starts):
                        title=clean(remaining[b:starts[j+1][1] if j+1<len(starts) else len(remaining)].lstrip(')]}> '))
                        rows.append((sec(v),title))
                else: rows.append((sec(first.group()),clean(remaining)))
            else:
                last=hits[-1]
                if chunk[last.end():].strip() not in ('',')',']','}','>'): continue
                title=clean(chunk[:last.start()].rstrip(' ([{<'))
                # A range at the end uses its first timestamp.
                v=last.group()
                if len(hits)>1 and re.fullmatch(r'\s*[-–—→]\s*',chunk[hits[-2].end():last.start()]):
                    v=hits[-2].group(); title=clean(chunk[:hits[-2].start()].rstrip(' ([{<'))
                rows.append((sec(v),title))
    valid=[(t,n) for t,n in rows if t is not None and n and (not duration or t<duration)]
    # Strip plain numeric prefixes only when they form a coherent list.
    nums=[re.match(r'^(\d{1,3})\s+(.+)$',n) for _,n in valid]
    if len(nums)>=3 and all(nums) and all(int(b.group(1))==int(a.group(1))+1 for a,b in zip(nums,nums[1:])):
        valid=[(t,m.group(2)) for (t,_),m in zip(valid,nums)]
    result=[]; seen=set()
    for t,n in valid:
        if t in seen or (result and t<result[-1]['start']): continue
        seen.add(t); result.append({'start':t,'title':close_brackets(n)})
    return result if len(result)>=3 else []

COMMENT_PROGRESS = {}
COMMENT_LOCK = threading.Lock()
def comment_status(key, **kw):
    with LOCK:
        if key not in COMMENT_PROGRESS and len(COMMENT_PROGRESS)>=128:
            COMMENT_PROGRESS.pop(next(iter(COMMENT_PROGRESS)))
        COMMENT_PROGRESS.setdefault(key,{}).update(kw)


class CommentProgressLogger:
    def __init__(self, key, previous, limit, delegate=None):
        self.key = key
        self.previous = previous
        self.limit = limit
        self.delegate = delegate
        self.retrieved = 0
        self.estimated_total = None

    def observe(self, message):
        message = str(message)

        match = re.search(
            r'Downloading ~(\d+) comments',
            message
        )

        if match:
            self.estimated_total = int(match.group(1))

        match = re.search(
            r'Downloading comment.*?\((\d+)/~(\d+|None)\)',
            message
        )

        if match:
            self.retrieved = max(
                self.retrieved,
                int(match.group(1))
            )

            if match.group(2) != 'None':
                self.estimated_total = int(match.group(2))

        match = re.search(
            r'Extracted (\d+) comments',
            message
        )

        if match:
            self.retrieved = max(
                self.retrieved,
                int(match.group(1))
            )

        comment_status(
            self.key,
            phase='retrieving',
            retrieved=self.retrieved,
            estimated_total=self.estimated_total,
            checked=self.previous,
            limit=self.limit
        )

    def debug(self, message):
        self.observe(message)
        if self.delegate:
            self.delegate.debug(message)

    def info(self, message):
        self.observe(message)
        if self.delegate and hasattr(self.delegate, 'info'):
            self.delegate.info(message)

    def warning(self, message):
        if self.delegate:
            self.delegate.warning(message)

    def error(self, message):
        if self.delegate:
            self.delegate.error(message)


def extract(url,comments=False,limit=0,progress_logger=None):
    opts={'quiet':True,'no_warnings':True,'skip_download':True,'noplaylist':True}
    if comments:
        opts['getcomments']=True
        opts['extractor_args']={'youtube':{'max_comments':[str(limit)]}}
    if progress_logger is not None:
        progress_logger.delegate=opts.get('logger')
        opts['logger']=progress_logger
        opts['quiet']=False
    with yt_dlp.YoutubeDL(opts) as y: return y.extract_info(url,download=False)
def codec_name(c):
    c=c.lower().split('.')[0]
    if c in ('hev1','hvc1','hevc','h265'): return 'H.265'
    if c in ('avc1','avc3','h264'): return 'H.264'
    if c.startswith('vp09') or c=='vp9': return 'VP9'
    if c.startswith('av01') or c=='av1': return 'AV1'
    if c=='vp8': return 'VP8'
    return c.upper()
# YTDL108_VIDEO_CHAPTER_NORMALIZATION
def normalize_video_chapters(chapters, duration=None):
    stamp=re.compile(r'(?<![\d:])(?:(?:\d{1,2}):)?\d{1,2}:\d{2}(?!\d)')
    result=[]
    for index,item in enumerate(chapters):
        start=int(item['start'])
        title=str(item['title']).strip()
        end=int(chapters[index+1]['start']) if index+1<len(chapters) else None
        found=list(stamp.finditer(title))
        # Only split at slash-delimited timestamps. A timestamp in ordinary prose
        # or in parenthesized duration metadata must not create a new chapter.
        splits=[]
        for m in found:
            prefix=title[:m.start()]
            if not re.search(r'[/|]\s*$',prefix):continue
            pieces=[int(x) for x in m.group().split(':')]
            sec=pieces[0]*60+pieces[1] if len(pieces)==2 else pieces[0]*3600+pieces[1]*60+pieces[2]
            if sec<=start or (end is not None and sec>=end) or (duration and sec>=duration):continue
            if splits and sec<=splits[-1][0]:continue
            splits.append((sec,m.start(),m.end()))
        if not splits:
            result.append({'start':start,'title':title})
            continue
        first=title[:splits[0][1]].strip(' /|')
        if not first:
            result.append({'start':start,'title':title})
            continue
        result.append({'start':start,'title':first})
        for j,(sec,a,b) in enumerate(splits):
            stop=splits[j+1][1] if j+1<len(splits) else len(title)
            name=title[b:stop].strip(' /|:-')
            if name:result.append({'start':sec,'title':name})
    return result

def chapter_source_quality(rows,duration=None):
    if not rows:return -1
    times=[r.get('start') for r in rows]
    if any(not isinstance(t,(int,float)) or t<0 or (duration and t>=duration) for t in times):return -1
    if any(b<=a for a,b in zip(times,times[1:])):return -1
    if any(not str(r.get('title','')).strip() for r in rows):return -1
    return len(rows)

def analyze_info(info):
    fm=info.get('formats') or []; videos=set(); audios=set(); codecs=set(); combos={}
    for f in fm:
        v=f.get('vcodec') or 'none'; a=f.get('acodec') or 'none'; h=f.get('height'); abr=f.get('abr') or (f.get('tbr') if v=='none' else None)
        if v!='none' and isinstance(h,int) and h>0:
            videos.add(h); c=codec_name(v); codecs.add(c); combos.setdefault(c,set()).add(h)
        if a!='none' and isinstance(abr,(float,int)) and abr>0: audios.add(round(abr))
    duration=info.get('duration')
    video=[{'start':int(c.get('start_time') or 0),'title':close_brackets(str(c.get('title') or 'Chapter'))} for c in info.get('chapters') or [] if c.get('start_time') is not None]
    video=normalize_video_chapters(video,duration)
    description=chapter_rows(info.get('description'),duration)
    # yt-dlp may infer chapters from description. Mark matching sets as description, not video.
    same=bool(video and description and len(video)==len(description) and all(abs(a['start']-b['start'])<=2 for a,b in zip(video,description)))
    sources=[]
    if video and not same: sources.append({'id':'video','label':f'Video ({len(video)})','source':'video','chapters':video})
    if description: sources.append({'id':'description','label':f'Description ({len(description)})','source':'description','chapters':description})
    # YTDL104_SUBTITLE_OPTIONS_VERIFIED
    subs=sorted((info.get('subtitles') or {}).keys())
    ordered=[x for x in ('H.265','H.264','VP9','AV1','VP8') if x in codecs]+sorted(codecs-{'H.265','H.264','VP9','AV1','VP8'})
    # Prefer a richer validated Description over Video; preserve both choices.
    sources.sort(key=lambda src: (chapter_source_quality(src.get('chapters') or [],duration),
                                  src.get('source')=='video'),reverse=True)
    return {'thumbnail':info.get('thumbnail') or '', 'title':info.get('title') or 'Untitled','duration':duration,'video':sorted(videos),'audio':sorted(audios),'codecs':ordered,'codec_heights':{k:sorted(v) for k,v in combos.items()},'subtitles':subs,'sources':sources,'id':info.get('id')}
def check_chapters(items,duration):
    if not isinstance(items,list) or len(items)>300: raise ValueError('Invalid chapter list')
    out=[]
    for row in items:
        start=int(row['start']); title=str(row['title']).strip()[:120]
        if start<0 or not title or (duration and start>=duration) or (out and start<=out[-1]['start']): raise ValueError('Chapters must be chronological and within video duration')
        out.append({'start':start,'title':close_brackets(title)})
    return out
def video_format(job):
    info=extract(job['url'])
    job['_format_info']=info
    height=int(job['video']); codec=str(job['codec'])
    formats=info.get('formats') or []
    videos=[f for f in formats if f.get('format_id') and f.get('vcodec') not in (None,'none')
            and f.get('height')==height and codec_name(str(f['vcodec']))==codec]
    if not videos: raise ValueError(f'No video format for {height}p / {codec}')
    def https_first(f):
        protocol=str(f.get('protocol') or '').lower()
        direct=protocol in ('https','http')
        return (0 if direct else 1, 0 if f.get('acodec') in (None,'none') else 1,
                -(f.get('fps') or 0), -(f.get('tbr') or 0))
    videos.sort(key=https_first)
    audio_target=int(job['audio']) if job.get('audio') else None
    audios=[f for f in formats if f.get('format_id') and f.get('acodec') not in (None,'none')
            and f.get('vcodec') in (None,'none')]
    audios.sort(key=lambda f:(0 if str(f.get('protocol') or '').lower() in ('https','http') else 1,
               abs((f.get('abr') or 0)-(audio_target or (f.get('abr') or 0))),
               -(f.get('abr') or 0)))
    # An audio stream may not match the reported rounded bitrate exactly.
    if not audios:
        combined=[f for f in videos if f.get('acodec') not in (None,'none')]
        if combined: return str(combined[0]['format_id'])
        raise ValueError('No audio-only stream available')
    return str(videos[0]['format_id'])+'+'+str(audios[0]['format_id'])

def ffmetadata(job):
    p=ROOT/('chapters-'+job['id']+'.ffmeta'); lines=[';FFMETADATA1']; rows=job['chapters']
    for i,c in enumerate(rows):
        end=rows[i+1]['start'] if i+1<len(rows) else int(job.get('duration') or c['start']+1)
        if end<=c['start']: continue
        title=c['title'].replace('\\','\\\\').replace('=','\\=').replace(';','\\;').replace('#','\\#').replace('\n',' ')
        lines+=['[CHAPTER]','TIMEBASE=1/1000',f'START={c["start"]*1000}',f'END={end*1000}',f'title={title}']
    p.write_text('\n'.join(lines)+'\n'); return p
# YTDL_104_RELIABILITY_HELPERS

def ytdl104_transient_error(message):
    """Retry network/server failures; do not retry permanent format or auth errors."""
    value=str(message or '').lower()
    permanent=('requested format is not available', 'unsupported url',
               'video unavailable', 'private video', 'sign in to confirm your age',
               'no space left on device', 'insufficient disk space',
               'invalid url', 'http error 401', 'http error 403',
               'http error 404')
    transient=('timed out', 'timeout', 'connection reset', 'connection aborted',
               'temporary failure', 'http error 429', 'http error 500',
               'http error 502', 'http error 503', 'http error 504',
               'signature', 'challenge', 'network is unreachable')
    return not any(x in value for x in permanent) and any(x in value for x in transient)

def ytdl104_validate_mkv(path):
    """Verify the final Matroska container has both video and audio."""
    import subprocess,json
    from pathlib import Path
    file=Path(path)
    if not file.is_file() or file.stat().st_size==0:
        raise RuntimeError('Final MKV missing or empty')
    run=subprocess.run(['ffprobe','-v','error','-show_entries',
                        'format=format_name:stream=codec_type',
                        '-of','json',str(file)],capture_output=True,text=True,timeout=45)
    if run.returncode:
        raise RuntimeError('FFprobe validation failed: '+run.stderr[-250:])
    data=json.loads(run.stdout)
    streams={x.get('codec_type') for x in data.get('streams',[])}
    if 'matroska' not in data.get('format',{}).get('format_name','') or not {'video','audio'} <= streams:
        raise RuntimeError('Output is not a valid MKV containing video and audio')
    return True

# YTDL_104_UI_AND_DISK_HELPERS

def ytdl104_progress_snapshot(downloaded, total=None, speed=None):
    """Return safe progress data; unknown values remain unknown."""
    def safe(v):
        try:
            f=float(v)
            return f if __import__('math').isfinite(f) and f>=0 else None
        except (TypeError,ValueError,OverflowError):
            return None
    d=safe(downloaded) or 0.0
    t=safe(total)
    rate=safe(speed)
    percent=round(min(100.0,100.0*d/t),1) if t and t>0 else None
    eta=round(max(0.0,t-d)/rate) if t and rate and rate>0 else None
    return {'percent':percent,'downloaded_mb':round(d/1048576,1),
            'total_mb':round(t/1048576,1) if t is not None else None,
            'speed_mbps':round(rate/1048576,2) if rate is not None else None,
            'eta_seconds':eta}

def ytdl104_has_disk_reserve(path, required_bytes=536870912):
    """Check free space on destination filesystem, not CloudShell root."""
    import shutil
    from pathlib import Path
    dest=Path(path)
    while not dest.exists() and dest!=dest.parent:
        dest=dest.parent
    return shutil.disk_usage(dest).free>=required_bytes

def friendly_download_error(text):
    msg=str(text or '')
    low=msg.lower()
    if 'no space left on device' in low or 'insufficient disk space' in low:
        return 'Insufficient disk space'
    if 'http error 429' in low: return 'Rate limit reached (HTTP 429)'
    if 'http error 403' in low: return 'Access denied by video source (HTTP 403)'
    if 'requested format is not available' in low or 'no video format' in low:
        return 'Selected video format unavailable'
    if 'network is unreachable' in low or 'connection timed out' in low:
        return 'Network connection interrupted'
    if 'ffmpeg' in low and ('error' in low or 'failed' in low):
        return 'Video processing failed'
    return msg[:240] or 'Download failed; see app logs'

def monitor_partial_files(job,stop):
    from pathlib import Path
    import shutil,time
    folder = _forge_stage_dir(job["id"])
    stem=job['save_as']+'.'
    ids=[x for x in str(job.get('format_ids') or '').split('+') if x]
    highwater={fid:0 for fid in ids}
    previous=0
    last=time.monotonic()
    smoothed=None
    while not stop.wait(3):
        try:
            if not folder.is_dir(): continue
            free=shutil.disk_usage(folder).free
            files=list(folder.iterdir())
            active=[]
            for fid in ids:
                prefix=stem+'f'+fid+'.'
                sizes=[]
                for path in files:
                    if not path.is_file() or not path.name.startswith(prefix): continue
                    name=path.name
                    if '.part-Frag' in name or name.endswith('.ytdl'): continue
                    if name.endswith('.part') or ('.part' not in name and not name.endswith('.tmp')):
                        sizes.append(path.stat().st_size)
                        if name.endswith('.part'): active.append(fid)
                if sizes: highwater[fid]=max(highwater[fid],max(sizes))
            downloaded=sum(highwater.values())
            timestamp=time.monotonic()
            interval=max(.01,timestamp-last)
            instantaneous=max(0,downloaded-previous)/interval
            last=timestamp
            previous=downloaded
            if instantaneous>1024:
                smoothed=instantaneous if smoothed is None else smoothed*.65+instantaneous*.35
            with LOCK:
                if job.get('state') not in ('downloading','processing'): return
                if free<100*1000000:
                    job['message']='Insufficient disk space'
                    job['disk_space_warning']=True
                    job['updated']=now()
                    save()
                    proc=ACTIVE.get(job['id'])
                    if proc is not None:
                        try: proc.terminate()
                        except OSError: pass
                    return
                if downloaded:
                    job['downloaded_mb']=round(max(float(job.get('downloaded_mb') or 0),downloaded/1000000),1)
                    total=job.get('total_mb')
                    if isinstance(total,(int,float)) and total>0:
                        percent=min(99.9,job['downloaded_mb']/total*100)
                        job['progress']=round(max(float(job.get('progress') or 0),percent),1)
                        if smoothed and smoothed>1024:
                            remaining=max(0,total*1000000-downloaded)
                            job['eta']=str(int(remaining/smoothed))+' s'
                    if smoothed and smoothed>1024:
                        job['speed']=f'{smoothed/1000000:.2f} MB/s'
                    if active:
                        job['message']='Downloading video' if active[0]==ids[0] else 'Downloading audio'
                    job['updated']=now()
                    save()
        except (OSError,ValueError,TypeError) as exc:
            print('Progress monitor:',exc,flush=True)

def estimate_job_size(job,info):
    ids=str(job.get('format_ids') or '').split('+')
    formats={str(f.get('format_id')):f for f in (info.get('formats') or [])}
    duration=info.get('duration') or job.get('duration')
    values=[]
    for fid in ids:
        f=formats.get(fid)
        if not f: return None
        size=f.get('filesize') or f.get('filesize_approx')
        if not size:
            bitrate=f.get('tbr') or f.get('vbr') or f.get('abr')
            if not bitrate or not duration: return None
            size=float(bitrate)*1000*float(duration)/8
        values.append(float(size))
    return round(sum(values)/1000000,1) if values else None

# YTDL104_SIDECAR_EMBED_GUARD
YTDL104_SUB_EXTS={'.vtt','.srt','.ass','.ssa','.ttml','.srv1','.srv2','.srv3','.json3'}

def ytdl104_sidecar_snapshot(directory, stem):
    """Snapshot only subtitle sidecars matching this job output stem."""
    base=Path(directory)
    if not base.is_dir():return set()
    return {str(p.resolve()) for p in base.iterdir()
            if p.is_file() and not p.is_symlink()
            and p.name.startswith(stem+'.') and p.suffix.lower() in YTDL104_SUB_EXTS}

def ytdl104_cleanup_embedded_sidecars(mkv, before):
    """Remove only NEW subtitle sidecars after FFprobe confirms embedded subtitles."""
    import json,subprocess
    output=Path(mkv)
    if not output.is_file() or output.suffix.lower()!='.mkv':return []
    probe=subprocess.run(['ffprobe','-v','error','-select_streams','s',
        '-show_entries','stream=index,codec_name:stream_tags=language','-of','json',str(output)],
        capture_output=True,text=True,timeout=45)
    if probe.returncode:return []
    tracks=json.loads(probe.stdout).get('streams',[])
    if not tracks:return []
    langs={(t.get('tags') or {}).get('language','').lower() for t in tracks}
    aliases={'en':'eng','eng':'en','es':'spa','spa':'es','fr':'fra','fra':'fr','de':'deu','deu':'de','pl':'pol','pol':'pl'}
    base=output.parent.resolve()
    removed=[]
    for f in output.parent.iterdir():
        if not f.is_file() or f.is_symlink() or f.suffix.lower() not in YTDL104_SUB_EXTS:continue
        if not f.name.startswith(output.stem+'.'):continue
        if str(f.resolve()) in before:continue
        if f.parent.resolve()!=base:continue
        # Match the subtitle language to an actual embedded track.
        suffix=f.name[len(output.stem)+1:-len(f.suffix)].lower().split('-')[0].split('_')[0]
        if not suffix or (suffix not in langs and aliases.get(suffix) not in langs):continue
        # A track must exist in MKV; do not infer success from yt-dlp console output.
        # Delete only files produced in this run. Historical files remain untouched.
        f.unlink()
        removed.append(f.name)
    return removed

def is_subtitle_error(message):
    text=str(message).lower()
    return ('subtitle' in text or 'caption' in text) and any(x in text for x in (
        'unable to download', 'error downloading', 'failed to download'))

def without_subtitles(command):
    # Only remove flags added for subtitle downloading/embedding.
    result=[]; i=0
    while i<len(command):
        if command[i] in ('--write-subs','--embed-subs'):
            i+=1; continue
        if command[i]=='--sub-langs':
            i+=2; continue
        result.append(command[i]); i+=1
    return result



import hashlib as _forge_hashlib
import os as _forge_os
import re as _forge_re
import shutil as _forge_shutil
import stat as _forge_stat
import tempfile as _forge_tempfile
from pathlib import Path as _ForgePath

class ForgePublishError(RuntimeError):
    pass

def _forge_hash(path):
    digest = _forge_hashlib.sha256()
    with path.open('rb') as stream:
        for block in iter(lambda: stream.read(4*1024*1024), b''):
            digest.update(block)
    return digest.hexdigest()

def _forge_stage_dir(job_id):
    jid = str(job_id)
    if not _forge_re.fullmatch(r'[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}', jid):
        raise ForgePublishError('Invalid staging job ID')
    return _ForgePath('/data/forge-local-stage') / jid

def _forge_output_parent(parent):
    base = parent.parent
    if not base.is_absolute() or base.resolve(strict=True) != base or not base.is_dir():
        raise ForgePublishError('Unsafe or missing output base')
    if parent.is_symlink():
        raise ForgePublishError('Output subdirectory is a symlink')
    parent.mkdir(mode=0o700, exist_ok=True)
    if parent.resolve(strict=True) != parent or not parent.is_dir():
        raise ForgePublishError('Unsafe output subdirectory')
    return parent


def _forge_verified_publish(source, destination,
                            expected=None, job=None):
    source = Path(source)
    destination = Path(destination)

    if (
        source.is_symlink()
        or not source.is_file()
        or source.resolve(strict=True) != source
    ):
        raise ForgePublishError(
            'Unsafe local MKV source'
        )

    parent = _forge_output_parent(
        destination.parent
    )

    if source == destination:
        raise ForgePublishError(
            'Source equals destination'
        )

    if destination.suffix.lower() != '.mkv':
        raise ForgePublishError(
            'Invalid publication extension'
        )

    if job is not None:
        _forge_report_stage(
            job, 'Verifying local MKV'
        )

    actual = _forge_hash(source)

    if expected is not None and actual != expected:
        raise ForgePublishError(
            'Local MKV SHA-256 mismatch'
        )

    expected = actual
    total = source.stat().st_size

    if destination.is_symlink():
        raise ForgePublishError(
            'Destination is a symlink'
        )

    if destination.exists():
        if not destination.is_file():
            raise ForgePublishError(
                'Destination is not a regular file'
            )

        if _forge_hash(destination) != expected:
            raise ForgePublishError(
                'Destination conflict; existing file retained'
            )

        return destination

    fd, tempname = _forge_tempfile.mkstemp(
        prefix=('.forge-'+str(job['id'])+'-' if job is not None else '.forge-'),
        suffix='.uploading',
        dir=parent
    )

    temp = Path(tempname)

    copied = 0
    last_update = 0.0

    try:
        with os.fdopen(fd, 'wb') as out, source.open('rb') as inp:
            while True:
                if job is not None:
                    _forge_assert_running(job)

                block = inp.read(4 * 1024 * 1024)

                if not block:
                    break

                out.write(block)
                copied += len(block)

                current = time.monotonic()

                if (
                    job is not None
                    and current - last_update >= 3
                ):
                    _forge_report_stage(
                        job,
                        f'Publishing MKV: '
                        f'{copied/1000000:.1f} / '
                        f'{total/1000000:.1f} MB',
                        copied,
                        total
                    )

                    last_update = current

            out.flush()

            if job is not None:
                _forge_report_stage(
                    job,
                    'Flushing network storage',
                    copied,
                    total
                )

            os.fsync(out.fileno())

        if job is not None:
            _forge_report_stage(
                job,
                'Verifying temporary destination'
            )

        if _forge_hash(temp) != expected:
            raise ForgeRetryablePublicationError(
                'Temporary destination SHA-256 mismatch'
            )

        if job is not None:
            _forge_assert_running(job)

        try:
            os.link(
                temp,
                destination,
                follow_symlinks=False
            )

        except FileExistsError as exc:
            raise ForgePublishError(
                'Destination appeared; not overwritten'
            ) from exc

        except OSError as exc:
            raise ForgePublishError(
                'No-clobber publish unavailable: '
                + str(exc)
            ) from exc

        if job is not None:
            _forge_report_stage(
                job,
                'Verifying final destination'
            )

        if _forge_hash(destination) != expected:
            raise ForgePublishError(
                'Final destination SHA-256 mismatch; '
                'local MKV and destination retained'
            )

        return destination

    except OSError as exc:
        raise ForgeRetryablePublicationError(
            'Network publication I/O error: ' + str(exc)
        ) from exc

    finally:
        try:
            temp.unlink(missing_ok=True)
        except OSError as exc:
            print(
                'Temporary publication cleanup deferred:',
                exc,
                flush=True
            )

def _forge_stage_output(original, job_id):
    original = _ForgePath(original)
    if not original.is_absolute() or not _forge_re.fullmatch(r'[0-9a-f-]{36}', str(job_id)):
        raise ForgePublishError('Unexpected output template or job identifier')
    root = _ForgePath('/data/forge-local-stage')
    root.mkdir(mode=0o700, exist_ok=True)
    directory = _forge_stage_dir(job_id)
    directory.mkdir(mode=0o700, exist_ok=True)
    if directory.resolve(strict=True) != directory:
        raise ForgePublishError('Unexpected local staging path')
    if _forge_shutil.disk_usage(directory).free < 2*1024**3:
        raise ForgePublishError('Less than 2 GiB free in local staging; download not started')
    return str(directory / original.name)


def _forge115_conflict(job,local,destination,checkpoint):
    folder=allowed_dir(job['directory'])
    if any(j.get('id')!=job['id'] and j.get('save_as')==job['save_as'] and Path(j.get('directory','')).resolve()==folder for j in JOBS):
        raise ForgePublishError('Destination belongs to another history entry; retained')
    if Path(job['save_as']).name!=job['save_as'] or destination!=folder/job['save_as']/(job['save_as']+'.mkv'):
        raise ForgePublishError('Unsafe conflict name')
    if destination.is_symlink() or destination.resolve()!=destination or not destination.is_file():
        raise ForgePublishError('Unsafe destination')
    if local.is_symlink() or not local.is_file() or local.resolve()!=local:
        raise ForgePublishError('Missing safe checkpoint MKV')
    if local.stat().st_size!=checkpoint['size'] or _forge_hash(local)!=checkpoint['sha256']:
        raise ForgePublishError('Checkpoint integrity mismatch')
    _forge_verify_local_recovery(job,local)
    _forge_assert_running(job)
    backup=destination.parent/('.forge-conflict-'+uuid.uuid4().hex)
    backup.mkdir(mode=0o700)
    old=backup/destination.name
    os.link(destination,old,follow_symlinks=False)
    if _forge_hash(old)!=_forge_hash(destination):
        raise ForgePublishError('Backup verification failed')
    _forge_assert_running(job)
    destination.unlink()
    print('CONFLICT_RETAINED:',old,flush=True)

def _forge115_local(job,destination):
    if not job.get('resume_requested') or job.get('publish_checkpoint'):
        return
    local=_forge_stage_dir(job['id'])/destination.name
    if not local.exists() and not local.is_symlink():
        return
    metadata=_forge_verify_local_recovery(job,local)
    _forge_create_publication_checkpoint(job,local,destination,bool(job.get('chapters')),'subtitle' in _forge_media_types(metadata))

def _forge115_stale_uploads(job, destination):
    parent=Path(destination).parent
    if not parent.is_dir() or parent.is_symlink() or parent.resolve()!=parent:
        return
    jid=str(job['id'])
    if not re.fullmatch(r'[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}',jid):
        raise ForgePublishError('Invalid upload job ID')
    prefix='.forge-'+jid+'-'
    for item in parent.iterdir():
        if item.name.startswith(prefix) and item.name.endswith('.uploading') and item.is_file() and not item.is_symlink():
            item.unlink()
            print('STALE_JOB_UPLOAD_REMOVED:',item.name,flush=True)

def _forge_resume_publication(job, destination):
    checkpoint = job.get('publish_checkpoint')
    if not checkpoint:
        return False

    local = _forge_stage_dir(job['id']) / destination.name

    if checkpoint.get('source') != str(local):
        raise ForgePublishError('Invalid publication checkpoint source')

    if checkpoint.get('destination') != str(destination):
        raise ForgePublishError('Invalid publication checkpoint destination')

    expected = checkpoint.get('sha256', '')

    if not re.fullmatch(r'[0-9a-f]{64}', expected):
        raise ForgePublishError('Invalid publication checkpoint SHA-256')
    _forge_assert_running(job)
    _forge115_stale_uploads(job,destination)

    if destination.is_symlink():
        raise ForgePublishError('Destination is a symlink')

    if destination.exists():
        if not destination.is_file() or _forge_hash(destination) != expected:
            if not job.get('resume_requested') or not destination.is_file():
                raise ForgePublishError('Destination conflict retained')
            _forge115_conflict(job,local,destination,checkpoint)
    if not destination.exists():
        if not local.is_file() or local.is_symlink():
            raise ForgePublishError('Checkpoint MKV is missing')

        if local.stat().st_size != checkpoint.get('size'):
            raise ForgePublishError('Checkpoint MKV size mismatch')

        with LOCK:
            if job.get('state') in ('cancelled', 'cancelling'):
                raise RuntimeError('Cancelled by user')
            job.update(
                state='processing',
                message='Resuming verified publication',
                updated=now()
            )
            save()

        _forge_verified_publish(local, destination, expected, job)

    with LOCK:
        if job.get('state') in ('cancelled', 'cancelling'):
            raise RuntimeError('Cancelled by user')

        checkpoint['state'] = 'completed'
        size = checkpoint['size']

        job.update(
            state='completed',
            progress=100,
            message='Completed; publication verified',
            final_size_bytes=size,
            downloaded_mb=round(size/1000000,1),
            total_mb=round(size/1000000,1),
            chapters_embedded=checkpoint.get('chapters_embedded',False),
            subtitles_embedded=checkpoint.get('subtitles_embedded',False),
            finished=now(),
            updated=now(),
            next_retry=None
        )
        save()

    return True



def _forge_check_local_space(directory, total_mb):
    free = _forge_shutil.disk_usage(directory).free
    reserve = 1024**3
    estimate = int(float(total_mb or 0) * 1000000)
    existing = sum(
        item.stat().st_size
        for item in Path(directory).iterdir()
        if item.is_file() and not item.is_symlink()
    )
    required = (
        max(estimate, estimate * 2 - existing) + reserve
        if estimate
        else 2 * 1024**3
    )
    if free < required:
        raise ForgePublishError(
            f'Insufficient local disk space: '
            f'{free // 1048576} MiB free; '
            f'{required // 1048576} MiB required'
        )


def _forge_http416(message):
    value = str(message or '').lower()
    return (
        'http error 416' in value
        or 'requested range not satisfiable' in value
        or 'range not satisfiable' in value
    )


def _forge_quarantine_partial_files(job):
    directory = _forge_stage_dir(job['id'])
    if not directory.exists():
        return 0

    if directory.resolve(strict=True) != directory:
        raise ForgePublishError('Unsafe staging directory')

    quarantine = directory / (
        '.range-recovery-' + uuid.uuid4().hex
    )
    quarantine.mkdir(mode=0o700)

    moved = 0
    prefix = job['save_as'] + '.'

    for item in directory.iterdir():
        if item.is_symlink() or not item.is_file():
            continue
        if not item.name.startswith(prefix):
            continue
        if '.part' in item.name or item.name.endswith('.ytdl'):
            item.rename(quarantine / item.name)
            moved += 1

    return moved


def _forge115_cleanup_artifacts(job, local):
    cp=job.get('publish_checkpoint') or {}
    if job.get('state')!='completed' or cp.get('state')!='completed': return []
    local=Path(local); name=job['save_as']
    if not name or Path(name).name!=name or name in ('.','..'): return []
    if local.parent!=_forge_stage_dir(job['id']) or cp.get('source')!=str(local): return []
    folder=allowed_dir(job['directory']); final=folder/name/(name+'.mkv')
    if cp.get('destination')!=str(final) or final.is_symlink() or not final.is_file() or final.resolve()!=final: return []
    if final.stat().st_size!=cp.get('size') or _forge_hash(final)!=cp.get('sha256'): return []
    if any(j.get('id')!=job['id'] and j.get('save_as')==name and Path(j.get('directory','')).resolve()==folder for j in JOBS): return []
    names={name+x for x in ('.temp.mkv','.meta','.ytdl','.mkv.part','.chaptertemp.mkv')}
    for fid in str(job.get('format_ids') or '').split('+'):
        if not re.fullmatch(r'[A-Za-z0-9_-]+',fid): continue
        for ext in ('mp4','m4a','webm','mkv','opus','aac'):
            stem=name+'.f'+fid+'.'+ext
            names.update((stem,stem+'.part',stem+'.ytdl'))
    removed=[]
    for base in (local.parent,final.parent):
        if not base.is_dir() or base.is_symlink() or base.resolve()!=base: continue
        for item in base.iterdir():
            if item.name not in names or item.is_symlink() or not item.is_file(): continue
            try: item.unlink(); removed.append(str(item))
            except OSError as exc: print('CLEANUP_DEFERRED:',exc,flush=True)
    if local.parent.is_dir() and not local.parent.is_symlink() and local.parent.resolve()==local.parent:
        for q in local.parent.iterdir():
            if not re.fullmatch(r'\.range-recovery-[0-9a-f]{32}',q.name) or q.is_symlink() or not q.is_dir():
                continue
            for item in q.iterdir():
                if item.name in names and (item.name.endswith('.part') or item.name.endswith('.ytdl')) and item.is_file() and not item.is_symlink():
                    try: item.unlink(); removed.append(str(item))
                    except OSError as exc: print('CLEANUP_DEFERRED:',exc,flush=True)
            try: q.rmdir()
            except OSError: pass
    print('ARTIFACTS_REMOVED:',len(removed),flush=True)
    return removed

def _forge_cleanup_completed(job, local):
    try:
        _forge115_cleanup_artifacts(job, local)
    except Exception as exc:
        print("Artifact cleanup deferred:", exc, flush=True)
    checkpoint = job.get('publish_checkpoint') or {}

    if checkpoint.get('state') != 'completed':
        return

    if checkpoint.get('source') != str(local):
        return

    if local.parent != _forge_stage_dir(job['id']):
        return

    if local.is_symlink() or not local.is_file():
        return

    try:
        if local.stat().st_size != checkpoint.get('size'):
            return
        if _forge_hash(local) != checkpoint.get('sha256'):
            return
        local.unlink()
        print('Verified local MKV cleaned up', flush=True)
    except OSError as exc:
        print('Local cleanup deferred:', exc, flush=True)



class ForgeRetryablePublicationError(ForgePublishError):
    pass


def _forge_assert_running(job):
    with LOCK:
        if job.get('state') in ('cancelled', 'cancelling'):
            raise RuntimeError('Cancelled by user')


def _forge_report_stage(job, message, done=None, total=None):
    with LOCK:
        _forge_assert_running(job)

        job['state'] = 'processing'
        job['message'] = message
        job['updated'] = now()

        if done is not None:
            job['publication_bytes'] = int(done)

        if total is not None:
            job['publication_total_bytes'] = int(total)

        save()

    print(
        'FORGE_STAGE:',
        job.get('id'),
        message,
        done,
        total,
        flush=True
    )


def _forge_probe_media(path):
    path = Path(path)

    if (
        path.is_symlink()
        or not path.is_file()
        or path.stat().st_size <= 0
    ):
        raise ForgePublishError(
            'Invalid recovery media file'
        )

    result = subprocess.run(
        [
            'ffprobe',
            '-v', 'error',
            '-show_streams',
            '-show_format',
            '-show_chapters',
            '-of', 'json',
            str(path)
        ],
        capture_output=True,
        text=True,
        timeout=90
    )

    if result.returncode:
        raise ForgePublishError(
            'Recovery FFprobe failed: '
            + result.stderr[-300:]
        )

    return json.loads(result.stdout)


def _forge_media_types(metadata):
    return {
        x.get('codec_type')
        for x in metadata.get('streams', [])
    }


def _forge_duration_matches(job, metadata):
    expected = float(job.get('duration') or 0)

    try:
        actual = float(
            metadata.get('format', {}).get('duration') or 0
        )
    except (TypeError, ValueError):
        return False

    if expected <= 0 or actual <= 0:
        return False

    return abs(expected - actual) <= max(
        5.0, expected * 0.005
    )


def _forge_verify_local_recovery(job, path):
    metadata = _forge_probe_media(path)

    if not {'video', 'audio'} <= _forge_media_types(metadata):
        raise ForgePublishError(
            'Recovered media lacks video or audio'
        )

    if not _forge_duration_matches(job, metadata):
        raise ForgePublishError(
            'Recovered media duration mismatch'
        )

    if 'matroska' not in metadata.get(
        'format', {}
    ).get('format_name', ''):
        raise ForgePublishError(
            'Recovered output is not Matroska'
        )

    expected = job.get('chapters') or []
    chapters = metadata.get('chapters') or []

    if expected:
        if len(chapters)==len(expected)+1 and expected[0]['start']>0:
            first=chapters[0]
            if abs(float(first.get('start_time') or 0))<0.05 and abs(float(first.get('end_time') or 0)-expected[0]['start'])<=1:
                chapters=chapters[1:]
        if len(chapters) != len(expected):
            raise ForgePublishError(
                'Recovered chapter count mismatch'
            )

        for actual, wanted in zip(chapters, expected):
            actual_start = float(
                actual.get('start_time') or 0
            )

            if abs(actual_start - wanted['start']) > 1:
                raise ForgePublishError(
                    'Recovered chapter timing mismatch'
                )

            actual_title = (
                actual.get('tags') or {}
            ).get('title', '')

            actual_title = {str(k).lower():v for k,v in (actual.get('tags') or {}).items()}.get('title','')
            if actual_title != wanted['title']:
                print('CHAPTER_TITLE_MISMATCH:', repr(actual.get('tags')), repr(wanted), flush=True)
                raise ForgePublishError(
                    'Recovered chapter title mismatch'
                )

    if job.get('subtitle', 'None') != 'None':
        if 'subtitle' not in _forge_media_types(metadata):
            raise ForgePublishError(
                'Recovery would lose requested subtitles'
            )

    return metadata


def _forge_safe_recovery_inputs(job, directory):
    directory = Path(directory)

    if not directory.is_dir() or directory.is_symlink():
        return []

    if directory.resolve(strict=True) != directory:
        return []

    name = job['save_as']

    if not name or Path(name).name != name:
        raise ForgePublishError(
            'Invalid recovery output name'
        )

    formats = str(
        job.get('format_ids') or ''
    ).split('+')

    formats = [
        item for item in formats
        if re.fullmatch(r'[A-Za-z0-9_-]+', item)
    ]

    if not formats:
        return []

    candidates = []

    for item in directory.iterdir():
        if item.is_symlink() or not item.is_file():
            continue

        if item.suffix.lower() not in (
            '.mp4', '.webm', '.m4a', '.mkv',
            '.opus', '.aac'
        ):
            continue

        if '.part' in item.name or '.temp.' in item.name:
            continue

        for fid in formats:
            if item.name == (
                name + '.f' + fid + item.suffix
            ):
                candidates.append(item)
                break

    return candidates


def _forge_copy_recovery_input(job, source, destination):
    source = Path(source)
    destination = Path(destination)

    if source.is_symlink() or not source.is_file():
        raise ForgePublishError(
            'Unsafe recovery source'
        )

    if destination.exists() or destination.is_symlink():
        raise ForgePublishError(
            'Recovery copy destination already exists'
        )

    before = source.stat()
    copied = 0
    digest = _forge_hashlib.sha256()

    with source.open('rb') as inp, destination.open('xb') as out:
        for block in iter(
            lambda: inp.read(4 * 1024 * 1024),
            b''
        ):
            _forge_assert_running(job)

            out.write(block)
            digest.update(block)
            copied += len(block)

        out.flush()
        os.fsync(out.fileno())

    after = source.stat()

    if (
        before.st_size != after.st_size
        or before.st_mtime_ns != after.st_mtime_ns
        or copied != before.st_size
    ):
        raise ForgePublishError(
            'Recovery input changed during copy'
        )

    if _forge_hash(destination) != digest.hexdigest():
        raise ForgePublishError(
            'Local recovery copy verification failed'
        )

    return destination


def _forge_recover_legacy_streams(job, folder):
    if not job.get('resume_requested'):
        return None

    if job.get('publish_checkpoint'):
        return None

    if job.get('subtitle', 'None') != 'None':
        return None

    source_dir = Path(folder) / job['save_as']
    candidates = _forge_safe_recovery_inputs(
        job, source_dir
    )

    for name in (job['save_as']+'.mkv',job['save_as']+'.temp.mkv'):
        candidate=source_dir/name
        if candidate.is_file() and not candidate.is_symlink() and candidate.resolve()==candidate:
            candidates.append(candidate)
    if not candidates:
        return None

    video = None
    audio = None
    combined = None

    for candidate in candidates:
        try:
            metadata = _forge_probe_media(candidate)
        except Exception:
            continue

        if not _forge_duration_matches(job, metadata):
            continue

        kinds = _forge_media_types(metadata)

        if {'video', 'audio'} <= kinds:
            combined = candidate

        elif 'video' in kinds:
            video = candidate

        elif 'audio' in kinds:
            audio = candidate

    inputs = (
        [combined]
        if combined
        else [video, audio]
        if video and audio
        else []
    )

    if not inputs:
        return None

    root = _forge_stage_dir(job['id'])
    root.mkdir(parents=True, exist_ok=True)

    if root.resolve(strict=True) != root:
        raise ForgePublishError(
            'Unsafe recovery staging path'
        )

    total = sum(item.stat().st_size for item in inputs)

    free = _forge_shutil.disk_usage(root).free

    if free < total * 2 + 1024**3:
        raise ForgePublishError(
            'Insufficient local space for recovery'
        )

    recovery = root / (
        '.legacy-recovery-' + uuid.uuid4().hex
    )

    recovery.mkdir(mode=0o700)

    _forge_report_stage(
        job, 'Recovering existing media'
    )

    local_inputs = []

    for index, item in enumerate(inputs):
        local = recovery / (
            str(index) + item.suffix
        )

        _forge_copy_recovery_input(
            job, item, local
        )

        local_inputs.append(local)

    output = recovery / 'recovered.mkv'

    command = [
        'ffmpeg',
        '-nostdin',
        '-n',
        '-v', 'error'
    ]

    for local in local_inputs:
        command += ['-i', str(local)]

    chapters = job.get('chapters') or []
    metadata_path = None

    if chapters:
        metadata_path = ffmetadata(job)

        metadata_index = len(local_inputs)

        command += [
            '-f', 'ffmetadata', '-i', str(metadata_path)
        ]

    if len(local_inputs) == 2:
        command += [
            '-map', '0:v:0',
            '-map', '1:a:0'
        ]

    else:
        command += [
            '-map', '0:v:0',
            '-map', '0:a:0'
        ]

    if chapters:
        command += [
            '-map_chapters', str(metadata_index)
        ]

    else:
        command += [
            '-map_chapters', '-1'
        ]

    command += [
        '-c', 'copy',
        str(output)
    ]

    _forge_report_stage(
        job,
        'Merging existing media and embedding chapters'
    )

    with LOCK:
        _forge_assert_running(job)

        process = subprocess.Popen(
            command,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            start_new_session=True
        )

        ACTIVE[job['id']] = process

    try:
        _, stderr = process.communicate()

        _forge_assert_running(job)

        if process.returncode:
            raise ForgePublishError(
                'Legacy recovery failed: '
                + stderr[-300:]
            )

    finally:
        with LOCK:
            if ACTIVE.get(job['id']) is process:
                ACTIVE.pop(job['id'], None)

        if metadata_path is not None:
            metadata_path.unlink(missing_ok=True)

    _forge_verify_local_recovery(job, output)

    final = root / (job['save_as'] + '.mkv')

    if final.exists() or final.is_symlink():
        raise ForgePublishError(
            'Existing local MKV retained without overwrite'
        )

    os.link(output, final)
    output.unlink()

    for local in local_inputs:
        local.unlink(missing_ok=True)

    try:
        recovery.rmdir()
    except OSError:
        pass

    print(
        'FORGE_LEGACY_RECOVERY_COMPLETE:',
        job.get('id'),
        final.stat().st_size,
        flush=True
    )

    return final


def _forge_create_publication_checkpoint(job, local, destination,
                                         chapter_embedded,
                                         subtitles_embedded):
    local = Path(local)
    destination = Path(destination)

    _forge_assert_running(job)

    if (
        local.is_symlink()
        or not local.is_file()
        or local.resolve(strict=True) != local
        or local.parent != _forge_stage_dir(job['id'])
    ):
        raise ForgePublishError(
            'Unsafe local publication source'
        )

    with local.open('rb') as stream:
        os.fsync(stream.fileno())

    expected = _forge_hash(local)

    with LOCK:
        _forge_assert_running(job)

        job['publish_checkpoint'] = {
            'state': 'publish_pending',
            'source': str(local),
            'destination': str(destination),
            'sha256': expected,
            'size': local.stat().st_size,
            'chapters_embedded': chapter_embedded,
            'subtitles_embedded': subtitles_embedded
        }

        save()



def worker(job):
    try:
        folder=allowed_dir(job['directory'])
        if not job.get('save_as') or Path(job['save_as']).name!=job['save_as'] or job['save_as'] in ('.','..'):
            raise ForgePublishError('Unsafe job output name')
        # YTDL104_CREATE_SAFE_DIRECTORY
        Path(folder).mkdir(parents=True, exist_ok=True)
        import shutil
        if shutil.disk_usage(folder).free < 150*1000000:
            raise RuntimeError('Insufficient disk space')

        with LOCK:
            if job['state'] in ('cancelled','cancelling'): raise RuntimeError('Cancelled by user')
            job.update(state='processing',message='Checking recoverable media' if job.get('resume_requested') or job.get('publish_checkpoint') else 'Preparing download',updated=now()); save()
        # YTDL104_DUPLICATE_STATUS_VERIFIED
        existing=folder/job['save_as']/(job['save_as']+'.mkv')
        _forge115_local(job,existing)
        if _forge_resume_publication(job, existing):
            _forge_cleanup_completed(
                job, _forge_stage_dir(job['id']) / existing.name
            )
            return
        if job.get('resume_requested') and not existing.is_symlink():
            recovered = _forge_recover_legacy_streams(
                job, folder
            )

            if recovered is not None:
                _forge_create_publication_checkpoint(
                    job,
                    recovered,
                    existing,
                    bool(job.get('chapters')),
                    False
                )

                _forge_resume_publication(
                    job, existing
                )

                _forge_cleanup_completed(
                    job, recovered
                )

                return

        if job.get('resume_requested') and (existing.exists() or existing.is_symlink()):
            raise ForgePublishError(
                'Legacy destination has no trusted SHA-256; retained without overwrite'
            )
        if existing.is_symlink():
            raise ForgePublishError('Destination is a symlink')
        if existing.is_file() and existing.stat().st_size>0:
            ytdl104_validate_mkv(existing)
            with LOCK:
                job.update(state='already_exists',message='Already exists',updated=now(),finished=now())
                save()
            return
        out=str(folder/job['save_as']/(job['save_as']+'.%(ext)s'))
        if job.get('range_recovery_pending'):
            _forge_quarantine_partial_files(job)
            with LOCK:
                job['range_recovery_pending']=False
                job['progress']=0
                job['downloaded_mb']=0.0
                save()

        selected_format=video_format(job)
        with LOCK: job['format_ids']=selected_format; job['state']='downloading'; job['message']='Downloading video'; job['total_mb']=estimate_job_size(job,job.pop('_format_info',{})); job['downloaded_mb']=0.0; save()
        # DEV candidate: download and finalization use local per-job staging.
        _forge_target = _ForgePath(out).parent
        out = _forge_stage_output(out, job["id"])
        _forge_check_local_space(
            Path(out).parent, job.get('total_mb')
        )
        sidecars_before=ytdl104_sidecar_snapshot(Path(out).parent, job['save_as'])
        cmd=['python3','-m','yt_dlp','--newline','--progress','--continue','--no-playlist','--js-runtimes','deno','--no-write-thumbnail','--merge-output-format','mkv','--remux-video','mkv','-f',selected_format,'-o',out,'--print','after_move:filepath:%(filepath)s','--progress-template','download:YTDL_PROGRESS:%(progress.downloaded_bytes)s:%(progress.total_bytes)s:%(progress.total_bytes_estimate)s:%(progress.speed)s:%(progress.eta)s']
        if job['subtitle']!='None': cmd+=['--write-subs','--sub-langs',job['subtitle'],'--embed-subs']
        # Prevent original chapters from being embedded if user explicitly ignored them.
        if job['chapters']: cmd+=['--embed-chapters']
        cmd.append(job['url'])
        stop_monitor=threading.Event()
        threading.Thread(target=monitor_partial_files,args=(job,stop_monitor),daemon=True).start()
        proc=subprocess.Popen(cmd,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True,bufsize=1,start_new_session=True)
        with LOCK: ACTIVE[job['id']]=proc
        final=None; err=''; subtitles_seen=False
        for line in proc.stdout:
            line=line.strip()
            if not line: continue
            print(line[:400],flush=True)
            if line.startswith('filepath:'): final=line[9:]
            if False and line.startswith('YTDL_PROGRESS:'):
                fields=line[len('YTDL_PROGRESS:'):].split(':')
                if len(fields)>=5:
                    def number(x):
                        try: return float(x) if x not in ('None','NA','') else None
                        except (ValueError,TypeError): return None
                    downloaded,total,estimate,speed,eta=map(number,fields[:5])
                    with LOCK:
                        if downloaded is not None:
                            job['downloaded_mb']=max(job.get('downloaded_mb') or 0,round(downloaded/1000000,1))
                        expected=total or estimate
                        if expected and expected>0:
                            job['total_mb']=round(expected/1000000,1)
                            if downloaded is not None: job['progress']=round(min(100,downloaded/expected*100),1)
                        if speed is not None: job['speed']=f'{speed/1000000:.2f} MB/s'
                        if eta is not None: job['eta']=str(int(eta))+' s'
                        job['updated']=now()
                        save()
                continue

            if '[EmbedSubtitle]' in line: subtitles_seen=True
            if '[Merger]' in line or '[VideoRemuxer]' in line:
                with LOCK: job['message']='Merging video and audio'; save()
            if '[EmbedSubtitle]' in line or '[EmbedChapters]' in line:
                with LOCK: job['message']='Embedding subtitles or chapters'; save()
            m=re.search(r'\[download\]\s+(\d+(?:\.\d+)?)%',line)
            with LOCK:
                if m: job['stream_progress']=float(m.group(1))
                if ' ETA ' in line: job['eta']=line.rsplit(' ETA ',1)[-1].split()[0]
                if ' at ' in line: job['speed']=line.rsplit(' at ',1)[-1].split(' ETA')[0][:45]
                if line.startswith('ERROR:'): err=line[:250]
        rc=proc.wait()
        with LOCK: cancelled=job['state']=='cancelling'
        if cancelled: raise RuntimeError('Cancelled by user')
        if rc and not cancelled and job.get('subtitle')!='None' and is_subtitle_error(err):
            # One fallback attempt without subtitles. Preserve video/audio .part files.
            with LOCK:
                job['subtitle_failed']=True
                job['subtitle_error']=err[:240]
                job['message']='Subtitles unavailable; continuing without subtitles'
                save()
            retry_cmd=without_subtitles(cmd)
            retry_proc=subprocess.Popen(retry_cmd,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,
                                        text=True,bufsize=1,start_new_session=True)
            with LOCK: ACTIVE[job['id']]=retry_proc
            retry_error=''
            for retry_line in retry_proc.stdout:
                retry_line=retry_line.strip()
                if retry_line.startswith('filepath:'): final=retry_line[9:]
                if retry_line.startswith('ERROR:'): retry_error=retry_line[:250]
                if retry_line: print(retry_line[:400],flush=True)
            rc=retry_proc.wait()
            with LOCK: cancelled=job.get('state')=='cancelling'
            if cancelled: raise RuntimeError('Cancelled by user')
            if rc: err=retry_error or 'Video/audio retry failed after subtitle error'
        if rc: raise RuntimeError(err or f'yt-dlp exited with {rc}')
        stop_monitor.set()
        # YTDL104_FINAL_SUBTITLE_STATUS_VERIFIED
        actual_subtitles=[]
        if final and Path(final).is_file():
            probe=subprocess.run(['ffprobe','-v','error','-select_streams','s',
                '-show_entries','stream_tags=language:stream=codec_name','-of','json',str(final)],
                capture_output=True,text=True,timeout=45)
            if probe.returncode==0:
                actual_subtitles=[(x.get('tags') or {}).get('language','und')
                    for x in json.loads(probe.stdout).get('streams',[])]
        with LOCK:
            job['saved_subtitles']=actual_subtitles
            save()
        chapter_embedded=False
        if job['chapters'] and final and Path(final).is_file():
            with LOCK: job['message']='Embedding chapters'; save()
            original=Path(final); meta=ffmetadata(job); tmp=original.with_name(original.stem+'.chaptertemp'+original.suffix)
            run=subprocess.run(['ffmpeg','-nostdin','-y','-i',str(original),'-i',str(meta),'-map','0','-map_metadata','0','-map_chapters','1','-c','copy',str(tmp)],capture_output=True,text=True)
            if run.returncode==0 and tmp.is_file(): os.replace(tmp,original); chapter_embedded=True
            else: tmp.unlink(missing_ok=True)
            meta.unlink(missing_ok=True)
        # YTDL_104_FINAL_MKV_GATE
        if not final or not ytdl104_validate_mkv(final):
            raise RuntimeError('Final MKV validation failed')
        removed_sidecars=ytdl104_cleanup_embedded_sidecars(final,sidecars_before) if final else []
        # DEV candidate: only verified MKV publication may reach completion.
        _forge_local = _ForgePath(final)
        if _forge_local.parent != _ForgePath(out).parent:
            raise ForgePublishError("MKV is outside local staging")
        retained_sidecars = [
            p.name for p in _forge_local.parent.iterdir()
            if p.is_file() and not p.is_symlink()
            and p.name.startswith(job['save_as']+'.')
            and p.suffix.lower() in YTDL104_SUB_EXTS
        ]

        with LOCK:
            job['retained_subtitle_sidecars'] = retained_sidecars
            job['saved_subtitles'] = actual_subtitles
            job['removed_subtitle_sidecars'] = removed_sidecars
            save()

        if retained_sidecars:
            print(
                'Extra subtitle sidecars retained in local staging',
                flush=True
            )

        if job.get('subtitle') != 'None' and not actual_subtitles:
            with LOCK:
                job['subtitle_failed'] = True
                job['subtitle_error'] = (
                    'No embedded subtitle tracks verified'
                )
                save()
        if _forge_local.is_symlink() or _forge_local.resolve() != _forge_local:
            raise ForgePublishError('Unsafe local MKV path')

        destination = _forge_target / _forge_local.name

        with LOCK:
            if job.get('state') in ('cancelled', 'cancelling'):
                raise RuntimeError('Cancelled by user')
            job.update(
                state='processing',
                message='Preparing verified publication',
                updated=now()
            )
            save()

        with _forge_local.open('rb') as stream:
            os.fsync(stream.fileno())

        expected = _forge_hash(_forge_local)

        with LOCK:
            job['publish_checkpoint'] = {
                'state': 'publish_pending',
                'source': str(_forge_local),
                'destination': str(destination),
                'sha256': expected,
                'size': _forge_local.stat().st_size,
                'chapters_embedded': chapter_embedded,
                'subtitles_embedded': bool(actual_subtitles)
            }
            save()

        _forge_resume_publication(job, destination)
        _forge_cleanup_completed(job, _forge_local)
        return
        # Keep the local MKV until queue and cleanup semantics are reviewed.
    except Exception as exc:
        with LOCK:
            cancelled=job.get('state')=='cancelling' or str(exc)=='Cancelled by user'
            retry_count=job.get('retries',0)
            if cancelled: job.update(state='cancelled',message='Cancelled',next_retry=None)
            elif isinstance(exc, ForgeRetryablePublicationError) and retry_count < 3:
                job.update(
                    state='retry_wait',
                    message='Publication retry in 5 minutes: '+str(exc)[:140],
                    next_retry=(datetime.now(timezone.utc)+timedelta(minutes=5)).isoformat(),
                    retries=retry_count+1
                )
            elif _forge_http416(str(exc)) and not job.get('range_recovery_attempted'):
                job['range_recovery_attempted']=True
                job['range_recovery_pending']=True
                job.update(
                    state='retry_wait',
                    message='HTTP 416: scheduled fresh range recovery',
                    next_retry=(datetime.now(timezone.utc)+timedelta(minutes=5)).isoformat(),
                    retries=retry_count+1
                )
            elif retry_count<3 and ytdl104_transient_error(str(exc)): job.update(state='retry_wait',message=str(exc)[:200],next_retry=(datetime.now(timezone.utc)+timedelta(minutes=5)).isoformat(),retries=retry_count+1)
            else: job.update(state='interrupted',message=str(exc)[:200],next_retry=None)
            print(
                'FORGE_WORKER_ERROR:',
                job.get('id'),
                type(exc).__name__,
                str(exc),
                flush=True
            )
            job.update(updated=now(),finished=now()); save()
    finally:
        if 'stop_monitor' in locals(): stop_monitor.set()
        with LOCK: ACTIVE.pop(job['id'],None)
def queue_job(data,scheduled=False):
    url=str(data.get('url','')).strip()
    if not valid_url(url): raise ValueError('Invalid YouTube URL')
    with LOCK:
        info=METADATA.get(url)
        if not info: raise ValueError('Analyze URL first')
        video=int(data.get('video')); audio=int(data.get('audio')) if data.get('audio') is not None else None
        codec=str(data.get('codec')); sub=str(data.get('subtitle','None'))
        if video not in info['video']: raise ValueError('Video quality unavailable')
        if audio is not None and audio not in info['audio']: raise ValueError('Audio quality unavailable')
        if codec not in info['codecs']: raise ValueError('Codec unavailable')
        if video not in info['codec_heights'].get(codec,[]): raise ValueError('Selected codec is unavailable at selected resolution')
        if sub!='None' and sub not in info['subtitles']: raise ValueError('Subtitle unavailable')
        chapters=check_chapters(data.get('chapters') or [],info['duration'])
        directory=str(allowed_dir(data.get('directory') or DEFAULT))
        name=clean_name(data.get('save_as') or info['title'])
        schedule=None
        if scheduled:
            m=re.fullmatch(r'(\d{2}):(\d{2})',str(data.get('time','')))
            if not m or int(m[1])>23 or int(m[2])>59: raise ValueError('Invalid schedule time')
            local=datetime.now(TZ); target=local.replace(hour=int(m[1]),minute=int(m[2]),second=0,microsecond=0)
            if target<=local: target+=timedelta(days=1)
            schedule=target.astimezone(timezone.utc).isoformat()
        job={'id':str(uuid.uuid4()),'url':url,'title':info['title'],'thumbnail':info.get('thumbnail') or '', 'save_as':name,'directory':directory,'duration':info['duration'],'video':video,'audio':audio,'codec':codec,'subtitle':sub,'chapters':chapters,'chapter_source':str(data.get('chapter_source','')) if chapters else '', 'state':'scheduled' if scheduled else 'queued','scheduled_for':schedule,'progress':0,'speed':'','eta':'','message':'Scheduled' if scheduled else 'Queued','started':now(),'updated':now(),'finished':None,'retries':0,'next_retry':None,'subtitles_embedded':False,'subtitle_failed':False,'subtitle_error':'','chapters_embedded':False}
        job['queue_rank']=max((int(x.get('queue_rank',i)) for i,x in enumerate(JOBS)),default=-1)+1
        JOBS.append(job); save()
        PREF.write_text(json.dumps({'directory':directory}))
        return job
def scheduler():
    while True:
        try:
            with LOCK:
                busy=bool(ACTIVE) or any(j['state'] in ('processing','downloading','cancelling') for j in JOBS)
                if not busy:
                    utc=datetime.now(timezone.utc)
                    ready=[]
                    for j in JOBS:
                        if j['state']=='queued': ready.append(j)
                        elif j['state']=='scheduled' and j.get('scheduled_for') and datetime.fromisoformat(j['scheduled_for'])<=utc: ready.append(j)
                        elif j['state']=='retry_wait' and j.get('next_retry') and datetime.fromisoformat(j['next_retry'])<=utc: ready.append(j)
                    if ready:
                        ready.sort(key=lambda j:(int(j.get('queue_rank',JOBS.index(j))),j['started']))
                        job=ready[0]; job['state']='processing'; save(); threading.Thread(target=worker,args=(job,),daemon=True).start()
        except Exception as exc: print('Scheduler:',exc,flush=True)
        time.sleep(2)
threading.Thread(target=scheduler,daemon=True).start()
class Handler(BaseHTTPRequestHandler):
    def allowed(self): return self.client_address[0] in ('127.0.0.1','::1','172.30.32.2')
    def log_message(self,*args): pass
    def reply(self,code,obj):
        body=json.dumps(obj,ensure_ascii=False).encode(); self.send_response(code); self.send_header('Content-Type','application/json; charset=utf-8'); self.send_header('Cache-Control','no-store'); self.send_header('Content-Length',str(len(body))); self.end_headers(); self.wfile.write(body)
    def body(self):
        size=int(self.headers.get('Content-Length','0'))
        if size<1 or size>100000: raise ValueError('Invalid request size')
        obj=json.loads(self.rfile.read(size))
        if not isinstance(obj,dict): raise ValueError('Expected JSON object')
        return obj
    def do_GET(self):
        if not self.allowed(): self.reply(403,{'error':'Ingress access only'}); return
        path=self.path.split('?',1)[0]
        if path in ('/','/index.html'):
            b=UI.read_bytes(); self.send_response(200); self.send_header('Content-Type','text/html; charset=utf-8'); self.send_header('Cache-Control','no-store'); self.send_header('Content-Length',str(len(b))); self.end_headers(); self.wfile.write(b)
        elif path in ('/app.js','/styles.css'):
            b=(UI.parent/path.lstrip('/')).read_bytes()
            self.send_response(200); self.send_header('Content-Type','application/javascript' if path.endswith('.js') else 'text/css'); self.send_header('Cache-Control','no-store'); self.send_header('Content-Length',str(len(b))); self.end_headers(); self.wfile.write(b)
        elif path=='/comment-progress':
            from urllib.parse import parse_qs,urlsplit
            key=parse_qs(urlsplit(self.path).query).get('id',[''])[0]
            with LOCK: status=dict(COMMENT_PROGRESS.get(key,{}))
            self.reply(200,status)
        elif path=='/health': self.reply(200,{'status':'ok','version':VERSION,'storage_available':DEFAULT.is_dir()})
        elif path=='/jobs':
            with LOCK: rows=sorted(JOBS,key=lambda j:(0 if j['state'] in ('downloading','processing','cancelling') else 1 if j['state'] in QUEUE_STATES else 2, int(j.get('queue_rank',JOBS.index(j))) if j['state'] in QUEUE_STATES else -datetime.fromisoformat(j['started']).timestamp()))[:20]
            self.reply(200,rows)
        elif path=='/timezone': self.reply(200,{'timezone':str(TZ)})
        elif path=='/preferences':
            try: prefs=json.loads(PREF.read_text())
            except Exception: prefs={'directory':str(DEFAULT)}
            self.reply(200,prefs)
        else: self.reply(404,{'error':'Not found'})
    def do_POST(self):
        if not self.allowed(): self.reply(403,{'error':'Ingress access only'}); return
        try:
            data=self.body(); path=self.path.split('?',1)[0]
            if path=='/analyze':
                url=str(data.get('url','')).strip()
                if not valid_url(url): raise ValueError('Invalid URL')
                raw=extract(url)
                if raw.get('_type') in ('playlist','multi_video') or raw.get('entries') is not None:
                    raise ValueError('Playlists and multi-video collections are not supported')
                formats=raw.get('formats') or []
                if not any(f.get('vcodec') not in (None,'none') for f in formats): raise ValueError('No video stream available')
                if not any(f.get('acodec') not in (None,'none') for f in formats): raise ValueError('No audio stream available')
                info=analyze_info(raw); METADATA[url]=info; FORMAT_DETAILS[url]=raw.get('formats') or []; SEARCH[url]={'seen':set(),'limit':0,'candidates':[],'limit_reached':False}
                self.reply(200,info)
            elif path=='/estimate':
                url=str(data.get('url','')).strip()
                if url not in METADATA: raise ValueError('Analyze URL first')
                video=int(data.get('video',0)); codec=str(data.get('codec','')); audio=int(data.get('audio',0))
                formats=FORMAT_DETAILS.get(url,[])
                vids=[f for f in formats if f.get('vcodec') not in ('none',None) and f.get('height')==video and codec_name(f['vcodec'])==codec]
                auds=[f for f in formats if f.get('acodec') not in ('none',None) and f.get('vcodec')=='none' and isinstance(f.get('abr'),(float,int))]
                def size(f):
                    for field in ('filesize','filesize_approx'):
                        n=f.get(field)
                        if isinstance(n,(float,int)) and n>0: return (float(n),field=='filesize')
                    bitrate=f.get('tbr') or f.get('vbr') or f.get('abr')
                    duration=METADATA[url].get('duration')
                    if isinstance(bitrate,(int,float)) and bitrate>0 and isinstance(duration,(int,float)) and duration>0:
                        return (float(bitrate)*1000*duration/8,False)
                    return (None,False)
                # Prefer video-only and audio-only streams, matching normal yt-dlp merging.
                vids.sort(key=lambda f:(f.get('acodec')=='none',f.get('tbr') or 0),reverse=True)
                auds.sort(key=lambda f:abs((f.get('abr') or 0)-audio))
                if not vids: raise ValueError('Selected video stream unavailable')
                v=vids[0]; a=auds[0] if auds else None
                vs,vexact=size(v); ass,aexact=size(a) if a else (0,True)
                if vs is None or ass is None:
                    self.reply(200,{'size_mb':None,'estimated':True}); return
                total=vs+ass
                self.reply(200,{'size_mb':round(total/1000000,1),'estimated':not(vexact and aexact)})
            elif path=='/comments':
                key=str(data.get('progress_id',''))[:100]
                url=data.get('url')
                with COMMENT_LOCK:
                    if url not in METADATA: raise ValueError('Analyze first')
                    cache=SEARCH.setdefault(url,{'seen':set(),'limit':0,'candidates':[],'limit_reached':False})
                    limit=min(cache['limit']+1000,100000)
                    def update(phase):
                        comment_status(key,phase=phase,checked=len(cache['seen']),found=len(cache['candidates']),limit=limit)
                    try:
                        update('retrieving')
                        if not cache['limit_reached']:
                            logger=CommentProgressLogger(
                                key,len(cache['seen']),limit
                            )
                            comment_status(key,retrieved=0,estimated_total=None)
                            info=extract(url,True,limit,progress_logger=logger)
                            comment_status(
                                key,
                                retrieved=len(info.get('comments') or [])
                            )
                            update('processing')
                            for c in info.get('comments') or []:
                                cid=str(c.get('id') or '')
                                if not cid or cid in cache['seen']: continue
                                chapters=chapter_rows(c.get('text'),METADATA[url]['duration'])
                                cache['seen'].add(cid)
                                if chapters: cache['candidates'].append({'id':'comment-'+cid,'label':f'Comment {len(cache["candidates"])+1} ({len(chapters)})','source':'comments','chapters':chapters,'author':c.get('author') or 'unknown','date':c.get('timestamp')})
                                update('processing')
                            cache['limit']=limit
                            received=len(info.get('comments') or [])
                            cache['limit_reached']=limit>=100000 or received<limit

                            if received<limit:
                                cache['end_reason']='no_more_returned'
                            elif limit>=100000:
                                cache['end_reason']='maximum_limit'
                            else:
                                cache['end_reason']=None
                        update('complete')
                        self.reply(200,{'candidates':cache['candidates'],'limit_reached':cache['limit_reached'],'checked':len(cache['seen']),'end_reason':cache.get('end_reason'),'requested_limit':cache['limit']})
                    except Exception:
                        update('error'); raise
            elif path=='/folders':
                folder=allowed_dir(data.get('path','/media'))
                children=[]
                try:
                    for x in folder.iterdir():
                        if x.is_dir() and not x.is_symlink(): children.append(x.name)
                except OSError as exc: raise ValueError(str(exc))
                parent=folder.parent if str(folder)!='/media' else folder
                self.reply(200,{'path':str(folder),'parent':str(parent),'folders':sorted(children,key=str.casefold)[:300]})
            elif path=='/download': self.reply(202,queue_job(data))
            elif path=='/schedule': self.reply(202,queue_job(data,True))
            elif path=='/cancel':
                with LOCK:
                    job=next((j for j in JOBS if j['id']==data.get('id')),None)
                    if not job or job['state'] not in RUNNING|{'queued','scheduled','retry_wait'}: raise ValueError('Job not cancellable')
                    proc=ACTIVE.get(job['id']); job['state']='cancelling' if job['state'] in RUNNING else 'cancelled'; job['next_retry']=None; save()
                if proc and proc.poll() is None: os.killpg(proc.pid,signal.SIGTERM)
                self.reply(200,{'ok':True})
            elif path=='/reorder':
                jid=str(data.get('id','')); direction=str(data.get('direction',''))
                if direction not in ('up','down'): raise ValueError('Invalid direction')
                with LOCK:
                    ordered=sorted((j for i,j in enumerate(JOBS) if j.get('state') in QUEUE_STATES),key=lambda j:(int(j.get('queue_rank',JOBS.index(j))),j['started']))
                    pos=next((i for i,j in enumerate(ordered) if j.get('id')==jid),None)
                    if pos is None: raise ValueError('Job is not waiting')
                    target=pos+(-1 if direction=='up' else 1)
                    if target<0 or target>=len(ordered): raise ValueError('Already at queue boundary')
                    ordered[pos],ordered[target]=ordered[target],ordered[pos]
                    for i,j in enumerate(ordered): j['queue_rank']=i
                    save()
                self.reply(200,{'ok':True})
            elif path=='/delete':
                jid=str(data.get('id',''))
                with LOCK:
                    job=next((j for j in JOBS if j.get('id')==jid),None)
                    if job is None: raise ValueError('Job not found')
                    if job.get('state') in ('downloading','processing','cancelling') or jid in ACTIVE:
                        raise ValueError('Cancel the active download and wait before deleting its history')
                    JOBS.remove(job)
                    save()
                self.reply(200,{'ok':True})
            elif path=='/resume':
                with LOCK:
                    job=next((j for j in JOBS if j['id']==data.get('id')),None)
                    if not job or job['id'] in ACTIVE or job['state'] not in ('failed','interrupted','cancelled','retry_wait'): raise ValueError('Cannot resume')
                    job.update(state='queued',next_retry=None,retries=0,message='Queued to resume',finished=None,resume_requested=True); save()
                self.reply(202,{'ok':True})
            else: self.reply(404,{'error':'Not found'})
        except RuntimeError as exc: self.reply(409,{'error':str(exc)})
        except Exception as exc: self.reply(400,{'error':str(exc)[:300]})
print('YT Concert Forge',VERSION,'ready; storage:',DEFAULT.is_dir(),flush=True)
ThreadingHTTPServer(('0.0.0.0',8765),Handler).serve_forever()
