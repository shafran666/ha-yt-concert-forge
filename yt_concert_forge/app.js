
(()=>{'use strict';const $=id=>document.getElementById(id);let managerFilter="All";
function setTheme(dark){const r=document.documentElement;r.style.setProperty('--app-bg',dark?'#101827':'#eef3fb');r.style.setProperty('--app-panel',dark?'#1e2b3e':'#fff');r.style.setProperty('--app-fg',dark?'#eef4fd':'#18283e');r.style.setProperty('--app-input',dark?'#101b2e':'#f8fafc');r.style.setProperty('--app-button',dark?'#344760':'#e2e8f0');r.style.colorScheme=dark?'dark':'light'}
function detectHADark(){try{const doc=window.parent.document;if(doc===document)return null;const root=doc.documentElement;const bg=getComputedStyle(root).getPropertyValue('--primary-background-color').trim();if(bg){const sample=doc.createElement('span');sample.style.color=bg;doc.body.append(sample);const rgb=getComputedStyle(sample).color.match(/\d+/g);sample.remove();if(rgb&&rgb.length>=3){const brightness=(Number(rgb[0])*299+Number(rgb[1])*587+Number(rgb[2])*114)/1000;return brightness<130}}}catch(e){}return null}
function syncTheme(){const mode=$('themeMode').value;const ha=detectHADark();setTheme(mode==='dark'||(mode==='auto'&&(ha!==null?ha:window.matchMedia('(prefers-color-scheme: dark)').matches)))}
$('themeMode').value='auto';$('themeMode').onchange=syncTheme;window.matchMedia('(prefers-color-scheme: dark)').addEventListener('change',syncTheme);syncTheme();setInterval(syncTheme,2500);
let appTimezone="UTC";let estimateToken=0;let meta=null,url='',sources=[],sourceIndex=-1,accepted=null,choices={},generation=0,searchLimit=false,folderPath='/media',busy=false;
async function api(path,body){const response=await fetch(path,{method:body?'POST':'GET',headers:{'Content-Type':'application/json'},body:body?JSON.stringify(body):undefined});const data=await response.json();if(!response.ok)throw Error(data.error||'Request failed');return data}
function notice(s){$('notice').textContent=s}function message(s){$('action').textContent=s}
function quality(id,items,selected){choices[id]=selected;const box=$(id);box.replaceChildren();items.forEach(value=>{const b=document.createElement('button');b.type='button';b.textContent=id==='video'?value+'p':id==='audio'?value+' kbps':value;b.className=value===selected?'selected':'';b.onclick=()=>{choices[id]=value;box.querySelectorAll('button').forEach(x=>x.classList.toggle('selected',x===b));if(id==='video')refreshCodecs();else if(id==='codec'||id==='audio')estimateSize()};box.append(b)})}
function refreshCodecs(){if(!meta)return;const codecs=meta.codecs.filter(c=>meta.codec_heights[c]?.includes(choices.video));const previous=choices.codec;quality('codec',codecs,codecs.includes(previous)?previous:codecs[0]);$('download').disabled=!codecs.length;$('schedule').disabled=!codecs.length;estimateSize()}
async function estimateSize(){const token=++estimateToken;const el=$('estimatedSize');if(!meta||!choices.video||!choices.codec){el.textContent='Estimated file size: Unavailable';return}el.textContent='Estimated file size: Calculating...';try{const result=await api('estimate',{url,video:choices.video,audio:choices.audio||0,codec:choices.codec});if(token!==estimateToken)return;el.textContent=result.size_mb==null?'Estimated file size: Unavailable':'Estimated file size: '+(result.estimated?'~':'')+result.size_mb.toLocaleString('en-US')+' MB'}catch(e){if(token===estimateToken)el.textContent='Estimated file size: Unavailable'}}
function english(s){return /^(en|eng|english)([-_.]|$)/i.test(s)}
function secondsToText(t){let a=[Math.floor(t/3600),Math.floor((t%3600)/60),t%60];if(!a[0])a.shift();return a.map(x=>String(x).padStart(2,'0')).join(':')}
function saveRows(){if(sourceIndex<0)return;const src=sources[sourceIndex];src.chapters=[...$('chapterRows').children].map(row=>{const [time,title]=[...row.querySelectorAll('input')].map(x=>x.value);const parts=time.trim().split(':').map(Number);let start=parts.reduce((a,n)=>a*60+n,0);return {start,title}})}
function showSources(){const box=$('sources');box.replaceChildren();sources.forEach((src,i)=>{const b=document.createElement('button');b.type='button';b.textContent=src.label;b.className=i===sourceIndex?'selected':'';b.onclick=()=>{saveRows();sourceIndex=i;accepted=null;renderChapters();showSources()};box.append(b)})}
function renderChapters(){const src=sources[sourceIndex];$('chapterRows').replaceChildren();if(!src){$('sourceTag').textContent='None';$('chapterStatus').textContent='No chapters found.';return}$('sourceTag').textContent=src.source;src.chapters.forEach(c=>{const row=document.createElement('div');row.className='chapterrow';for(const [i,value] of [secondsToText(c.start),c.title].entries()){const inp=document.createElement('input');inp.value=value;inp.setAttribute('aria-label',i?'Chapter name':'Timestamp');inp.onchange=saveRows;row.append(inp)}$('chapterRows').append(row)});let desc=src.chapters.length+' chapters selected automatically from '+src.source;if(src.source==='comments'){let date='date unavailable';if(src.date){const d=new Date(Number(src.date)*1000);if(!isNaN(d))date=d.toLocaleDateString('en-GB')}desc+=' by '+(src.author||'unknown')+', '+date}$('chapterStatus').textContent=desc+'. Accept, edit, or ignore.'}
function resetForm(){generation++;resetCommentProgress();url='';meta=null;sources=[];sourceIndex=-1;accepted=null;searchLimit=false;$('url').value='';$('saveas').value='';$('title').textContent='';$('duration').textContent='';$('videoPreview').style.display='none';$('previewImage').removeAttribute('src');$('videoPreview').style.display='none';$('previewImage').removeAttribute('src');for(const id of ['video','audio','codec','sources','chapterRows'])$(id).replaceChildren();$('subs').replaceChildren();const op=document.createElement('option');op.value='None';op.textContent='None';$('subs').append(op);$('sourceTag').textContent='None';$('estimatedSize').textContent='Estimated file size: Unavailable';$('chapterStatus').textContent='No video loaded.';$('download').disabled=true;$('schedule').disabled=true;$('next').disabled=true;notice('Paste a new video URL.');$('url').focus()}
async function analyze(){const thisUrl=$('url').value.trim();const token=++generation;resetCommentProgress();url=thisUrl;meta=null;accepted=null;searchLimit=false;sources=[];sourceIndex=-1;$('download').disabled=true;$('schedule').disabled=true;$('next').disabled=true;$('estimatedSize').textContent='Estimated file size: Unavailable';$('videoPreview').style.display='block';$('previewLoading').style.display='block';$('previewImage').style.display='none';notice('Loading video information...');$('title').textContent='';$('saveas').value='';$('duration').textContent='';for(const id of ['video','audio','codec','sources','chapterRows'])$(id).replaceChildren();try{const result=await api('analyze',{url:thisUrl});if(token!==generation)return;meta=result;const img=$('previewImage');const src=result.thumbnail||thumbnailFor({url:thisUrl});if(src){img.onload=()=>{$('previewLoading').style.display='none';img.style.display='block'};img.onerror=()=>{$('previewLoading').textContent='Thumbnail unavailable';img.style.display='none'};img.src=src}else{$('previewLoading').textContent='Thumbnail unavailable'}sources=result.sources||[];sourceIndex=sources.length?0:-1;$('title').textContent=result.title;$('saveas').value=result.title;$('duration').textContent=result.duration?Math.round(result.duration/60)+' min':'Duration unavailable';const visibleQualities=result.video.filter(v=>v>=480);const offered=visibleQualities.length?visibleQualities:(result.video.length?[result.video.at(-1)]:[]);quality('video',offered,offered.at(-1));quality('audio',result.audio,result.audio.at(-1));refreshCodecs();$('subs').replaceChildren();for(const s of ['None',...result.subtitles]){const o=document.createElement('option');o.value=s;o.textContent=s==='None'?'None':english(s)?'English ('+s+')':s;$('subs').append(o)}$('subs').value=result.subtitles.find(english)||'None';showSources();renderChapters();commentControls();notice('Video information loaded. Review options and chapters.');if(!sources.length){$('chapterStatus').textContent='No chapters in video or description. Searching comments...';await findComments(token)}}catch(e){if(token===generation)notice('Analysis failed: '+e.message)}}
let delay;$('url').oninput=()=>{clearTimeout(delay);delay=setTimeout(analyze,700)};

let commentPending=false;
let commentStarted=0;
let commentProgressGeneration=-1;
let commentLastChecked=0;
let commentRetrieved=0;
let commentEstimatedTotal=null;
let commentLastFound=0;
let commentRequestedLimit=0;

function commentElapsed(){
    const seconds=Math.max(
        0,Math.floor((Date.now()-commentStarted)/1000)
    );
    return String(Math.floor(seconds/60)).padStart(2,'0')
        +':'+String(seconds%60).padStart(2,'0');
}

function commentControls(){
    const locked=commentPending||commentRun||searchLimit;
    $('next').disabled=locked||!meta;
    $('allComments').disabled=locked||!meta;
    $('stopComments').hidden=!(commentPending||commentRun);
    $('stopComments').disabled=commentAbort;
}

function resetCommentProgress(){
    commentRetrieved=0;
    commentEstimatedTotal=null;
    commentStarted=0;
    commentProgressGeneration=-1;
    commentLastChecked=0;
    commentLastFound=0;
    commentRequestedLimit=0;
}

async function findComments(token){

    if(commentPending||token!==generation||searchLimit)
        return false;

    if(commentProgressGeneration!==token){
        resetCommentProgress();
        commentProgressGeneration=token;
    }

    if(!commentRun){
        commentAbort=false;
        commentStarted=Date.now();
    }

    if(!commentStarted)
        commentStarted=Date.now();

    commentPending=true;
    commentRetrieved=0;
    commentEstimatedTotal=null;

    const id=Date.now()+'-'+Math.random();

    let done=false;
    let timer;

    commentControls();

    function updateText(phase){
        if(token!==generation)return;

        if(commentAbort)
            phase='Stopping after current batch...';

        $('chapterStatus').textContent=
            phase+
            ' Retrieved: '+commentRetrieved+
            ' / '+commentRequestedLimit+
            ' | Checked: '+commentLastChecked+
            ' | '+commentLastFound+
            ' setlists | Elapsed: '+commentElapsed();
    }

    commentRequestedLimit=Math.min(
        100000,commentRequestedLimit+1000
    );

    updateText('Retrieving comments...');

    async function poll(){

        if(done||token!==generation)return;

        try{

            const st=await api(
                'comment-progress?id='+encodeURIComponent(id)
            );

            if(done||token!==generation)return;

            if(Number.isInteger(st.retrieved))
                commentRetrieved=st.retrieved;

            if(Number.isInteger(st.estimated_total))
                commentEstimatedTotal=st.estimated_total;

            if(Number.isInteger(st.checked))
                commentLastChecked=st.checked;

            if(Number.isInteger(st.found))
                commentLastFound=st.found;

            if(Number.isInteger(st.limit))
                commentRequestedLimit=st.limit;

            updateText(
                st.phase==='processing'
                ?'Processing comments...'
                :'Retrieving comments...'
            );

        }catch(e){

            if(!done&&token===generation)
                updateText('Retrieving comments...');

        }

        if(!done&&token===generation)
            timer=setTimeout(poll,300);
    }

    timer=setTimeout(poll,300);

    try{

        const result=await api(
            'comments',{url,progress_id:id}
        );

        if(token!==generation)return false;

        const oldIds=new Set(sources.map(s=>s.id));

        const newItems=(result.candidates||[])
            .filter(s=>!oldIds.has(s.id));

        sources.push(...newItems);

        searchLimit=!!result.limit_reached;

        commentLastChecked=result.checked;

        commentLastFound=(result.candidates||[]).length;

        if(Number.isInteger(result.requested_limit))
            commentRequestedLimit=result.requested_limit;

        if(newItems.length){
            sourceIndex=sources.length-newItems.length;
            showSources();
            renderChapters();
        }

        let ending='Batch complete';

        if(commentAbort)
            ending='Search stopped';
        else if(result.end_reason==='exhausted')
            ending='Search complete: No more comments returned';
        else if(result.end_reason==='maximum_limit')
            ending='Maximum limit of 100000 comments reached';
        else if(result.end_reason==='no_more_returned')
            ending='Search complete: No more comments returned';
        else if(searchLimit)
            ending='Search complete';

        $('chapterStatus').textContent=
            ending+' | '+commentLastChecked+
            ' comments checked | '+commentLastFound+
            ' setlists found | Elapsed: '+commentElapsed();

        return true;

    }catch(e){

        if(token===generation)
            $('chapterStatus').textContent=
                'Comment search failed: '+e.message;

        return false;

    }finally{

        done=true;
        clearTimeout(timer);
        commentPending=false;

        if(!commentRun)
            commentAbort=false;

        commentControls();
    }
}

$('next').onclick=()=>{if(meta&&!searchLimit)findComments(generation)};
$('ignore').onclick=()=>{accepted={chapters:[],source:''};$('chapterStatus').textContent='Chapters ignored. Select a source again to enable them.'};
async function listFolders(path){const d=await api('folders',{path});folderPath=d.path;const box=$('folderitems');box.replaceChildren();const up=document.createElement('button');up.type='button';up.textContent='📁 ... (Parent directory)';up.disabled=d.path===d.parent;up.onclick=()=>listFolders(d.parent).catch(e=>message(e.message));box.append(up);for(const name of d.folders){const b=document.createElement('button');b.type='button';b.textContent='📁 '+name;b.onclick=()=>listFolders(d.path.replace(/\/$/,'')+'/'+name).catch(e=>message(e.message));box.append(b)}const current=document.createElement('div');current.className='muted';current.textContent='Current: '+d.path;box.append(current)}
$('browse').onclick=async()=>{try{await listFolders($('directory').value||'/media');$('folderbox').hidden=false}catch(e){message('Folder browser: '+e.message)}};
$('choose').onclick=()=>{$('directory').value=folderPath;$('folderbox').hidden=true};$('closeFolder').onclick=()=>{$('folderbox').hidden=true};
function payload(){if(!meta)throw Error('Analyze a video first');if(!choices.video||!choices.codec)throw Error('Select a compatible video quality and codec');saveRows();const src=sources[sourceIndex];let chapters=[],chapterSource='';if(accepted?.chapters?.length===0){chapters=[]}else if(src){let last=-1;for(const c of src.chapters){if(!Number.isFinite(c.start)||c.start<0||c.start<=last||!c.title.trim()||(meta.duration&&c.start>=meta.duration))throw Error('Check chapter timestamps and names');last=c.start}chapters=src.chapters.map(c=>({...c}));chapterSource=src.source}return {url,save_as:$('saveas').value,directory:$('directory').value,video:choices.video,audio:choices.audio||null,codec:choices.codec,subtitle:$('subs').value,chapters,chapter_source:chapterSource}}
async function submit(schedule){if(busy)return;try{busy=true;const data=payload();if(schedule)data.time=$('time').value;const result=await api(schedule?'schedule':'download',data);resetForm();message(schedule?'Download scheduled. Ready for another URL.':'Download queued. Ready for another URL.');await refresh()}catch(e){message('Cannot add download: '+e.message)}finally{busy=false}}
$('download').onclick=()=>submit(false);$('schedule').onclick=()=>submit(true);
const icons={up:'<path d="M12 19V5m-6 6 6-6 6 6"/>',down:'<path d="M12 5v14m-6-6 6 6 6-6"/>',cancel:'<path d="M5 5l14 14M19 5 5 19"/>',resume:'<path d="M3 12a9 9 0 1 0 3-6M3 4v5h5"/>'};
function icon(name){return '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">'+icons[name]+'</svg>'}
function actionButton(name,text,callback){const b=document.createElement('button');b.type='button';b.title=text;b.setAttribute('aria-label',text);b.innerHTML=icon(name)+' <span>'+text+'</span>';b.onclick=callback;return b}
function group(j){const s=j.state;if(['downloading','processing','cancelling'].includes(s))return 'Downloading';if(s==='queued')return 'Queued';if(s==='scheduled')return 'Scheduled';if(s==='completed'||s==='already_exists')return 'Completed';return 'Failed'}
let jobsCache=[];
function thumbnailFor(j){if(j.thumbnail&&typeof j.thumbnail==='string'&&j.thumbnail.startsWith('https://'))return j.thumbnail;try{const u=new URL(j.url);const id=u.hostname==='youtu.be'?u.pathname.slice(1):u.searchParams.get('v');if(id&&/^[A-Za-z0-9_-]{11}$/.test(id))return 'https://i.ytimg.com/vi/'+id+'/hqdefault.jpg'}catch(e){}return ''}
function renderManager(){const jobs=jobsCache;const tabs=['All','Downloading','Queued','Scheduled','Completed','Failed'];const filters=$('managerFilters');filters.replaceChildren();for(const t of tabs){const count=t==='All'?jobs.length:jobs.filter(j=>group(j)===t).length;const b=document.createElement('button');b.type='button';b.className=t===managerFilter?'selected':'';b.textContent=t+' ('+count+')';b.onclick=()=>{managerFilter=t;renderManager()};filters.append(b)}const box=$('history');box.replaceChildren();const visible=jobs.filter(j=>managerFilter==='All'||group(j)===managerFilter);if(!visible.length){box.textContent='No matching downloads.';return}
const waiting=jobs.filter(j=>['queued','scheduled','retry_wait'].includes(j.state)).sort((a,b)=>(a.queue_rank??0)-(b.queue_rank??0));
for(const j of visible){const div=document.createElement('div');div.className='job';const top=document.createElement('div');top.className='row';const title=document.createElement('strong');title.textContent=j.save_as||j.title;const badge=document.createElement('span');badge.className='tag';badge.textContent=j.state==='scheduled'?'Scheduled · '+new Date(j.scheduled_for).toLocaleString('en-GB',{timeZone:appTimezone}):j.state==='retry_wait'?'Retry pending':j.state;top.append(title,badge);const thumb=thumbnailFor(j);if(thumb){const image=document.createElement('img');image.src=thumb;image.alt='Video thumbnail';image.loading='lazy';image.referrerPolicy='no-referrer';image.style.cssText='width:128px;max-width:34%;aspect-ratio:16/9;object-fit:cover;border-radius:7px;float:left;margin:8px 12px 8px 0';image.onerror=()=>{image.replaceWith(Object.assign(document.createElement('span'),{textContent:'Video'}))};div.append(image)}div.append(top);
if(['queued','processing','downloading','cancelling'].includes(j.state)){const bar=document.createElement('div');bar.className='progress';const fill=document.createElement('div');fill.style.width=Math.max(0,Math.min(100,j.progress||0))+'%';bar.append(fill);div.append(bar)}
const details=document.createElement('div');details.className='muted';const audio=j.audio?j.audio+' kbps':'Best available';const subs=j.state==='completed'?(j.saved_subtitles?.length?j.saved_subtitles.join(', '):'None'):j.state==='completed'?(j.saved_subtitles?.length?j.saved_subtitles.join(', '):'None'):j.subtitle==='None'?'None':j.subtitle_failed?'Unavailable ('+j.subtitle+')':j.subtitles_embedded?'Embedded '+j.subtitle:'Pending subtitle verification';const chapters=j.chapters?.length?j.chapters.length+' (from '+(j.chapter_source||'selected source')+')'+(j.state==='completed'&&!j.chapters_embedded?' · embed unconfirmed':''):'None';details.textContent=new Date(j.started).toLocaleString('en-GB',{timeZone:appTimezone})+' · Video '+j.video+'p · Audio '+audio+' · '+j.codec+' | Subtitles: '+subs+' | Chapters: '+chapters+' | '+Number(j.progress||0).toFixed(1)+'% · '+(j.downloaded_mb!=null?Number(j.downloaded_mb).toFixed(1)+' MB':'0.0 MB')+(j.total_mb!=null?' / '+Number(j.total_mb).toFixed(1)+' MB':'')+' · '+(j.speed||'')+(j.eta?' · ETA '+j.eta:'')+' · '+(j.message||'');div.append(details);
/* YTDL104_STAGE_HISTORY_UI */
 const historyRow=document.createElement('div');historyRow.className='muted';
 const stageNames=(j.stage_history||[]).map(x=>x.stage).filter((x,i,a)=>i===0||x!==a[i-1]);
 historyRow.textContent=stageNames.length?'Stages: '+stageNames.join(' → '):'Stages: not recorded';
 div.append(historyRow);
 const controls=document.createElement('div');controls.className='actions';controls.style.marginTop='7px';
if(['queued','scheduled','retry_wait'].includes(j.state)){const idx=waiting.findIndex(x=>x.id===j.id);const up=actionButton('up','Move up',async()=>{try{await api('reorder',{id:j.id,direction:'up'});refresh()}catch(e){message(e.message)}});up.disabled=idx<=0;controls.append(up);const down=actionButton('down','Move down',async()=>{try{await api('reorder',{id:j.id,direction:'down'});refresh()}catch(e){message(e.message)}});down.disabled=idx<0||idx===waiting.length-1;controls.append(down)}
if(['failed','interrupted','cancelled','retry_wait'].includes(j.state))controls.append(actionButton('resume','Resume now',async()=>{try{await api('resume',{id:j.id});refresh()}catch(e){message(e.message)}}));
if(['queued','processing','downloading','scheduled','retry_wait'].includes(j.state))controls.append(actionButton('cancel','Pause',async()=>{try{await api('cancel',{id:j.id});refresh()}catch(e){message(e.message)}}));
const del=actionButton('cancel','Delete from queue',async()=>{if(!confirm('Remove this entry from Download Manager? Video files will NOT be deleted.'))return;try{await api('delete',{id:j.id});refresh()}catch(e){message(e.message)}});del.disabled=['downloading','processing','cancelling'].includes(j.state);controls.append(del);div.append(controls);div.style.display='flow-root';box.append(div)}}
async function refresh(){try{jobsCache=await api('jobs');renderManager()}catch(e){$('history').textContent='Download Manager unavailable: '+e.message}}
let commentRun=false,commentAbort=false,commentChecked=0;

async function searchAllComments(){

    if(commentRun||commentPending||!meta||searchLimit)
        return;

    commentRun=true;
    commentAbort=false;

    const searchGeneration=generation;

    if(commentProgressGeneration!==generation){
        resetCommentProgress();
        commentProgressGeneration=generation;
    }

    commentStarted=Date.now();

    commentControls();

    try{

        for(let n=0;n<100;n++){

            if(commentAbort||searchLimit||
                searchGeneration!==generation)
                break;

            const ok=await findComments(searchGeneration);

            if(!ok||commentAbort||searchLimit)
                break;

            await new Promise(
                resolve=>setTimeout(resolve,1000)
            );
        }

        if(commentAbort&&searchGeneration===generation){

            $('chapterStatus').textContent=
                'Search stopped | '+commentLastChecked+
                ' comments checked | '+commentLastFound+
                ' setlists found | Elapsed: '+commentElapsed();

        }

    }finally{

        commentRun=false;
        commentAbort=false;
        commentControls();

    }
}

$('allComments').onclick=searchAllComments;
$('stopComments').onclick=()=>{
    commentAbort=true;
    $('chapterStatus').textContent=
        'Stopping after current batch...';
    commentControls();
};
api('timezone').then(data=>{appTimezone=data.timezone||'UTC';const label=$('time').closest('label');if(label&&label.firstChild)label.firstChild.textContent='Schedule time'}).catch(()=>{});
api('preferences').then(p=>{if(p.directory)$('directory').value=p.directory}).catch(()=>{});refresh();setInterval(refresh,3000);
})();
