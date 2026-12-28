import { useEffect, useRef, useState } from 'react';
import type { ReactNode } from 'react';
import { X, Folder, FileText, FileImage, FileVideo, FileAudio, File, FileSpreadsheet, FileArchive, Check, ChevronDown, Download, LoaderCircle } from 'lucide-react';
import type { DriveFile, PreviewData } from './types';
import { api, mutate } from './api';
import { kind, size } from './utils';

export function FileIcon({name,size:dimension=21}:{name:string;size?:number}) {
 const type=kind(name),ext=name.split('.').pop()?.toLowerCase();
 const Icon=type==='image'?FileImage:type==='video'?FileVideo:type==='audio'?FileAudio:type==='text'||type==='pdf'||ext==='docx'?FileText:['xls','xlsx','csv'].includes(ext||'')?FileSpreadsheet:ext==='pptx'?FileVideo:['zip','rar','7z'].includes(ext||'')?FileArchive:File;
 return <span className={`file-icon ${type}`}><Icon size={dimension} strokeWidth={type==='pdf'?1.8:1.6}/>{type==='pdf'&&<small>PDF</small>}</span>;
}
export function Thumbnail({file}:{file:DriveFile}) {
 const [failed,setFailed]=useState(false);
 return <div className="file-thumbnail">{kind(file.filename)==='image'&&file.size<=10*1024*1024&&!failed&&!file.trashed_at&&!file.deleting?<img src={`/api/v1/objects/${file.id}/preview`} loading="lazy" alt="" onError={()=>setFailed(true)}/>:<><FileIcon name={file.filename} size={69}/><span>{file.deleting?'حذف در انتظار تکمیل':file.filename.split('.').pop()?.toUpperCase()}</span></>}</div>;
}
export function Spinner({label='در حال بارگذاری…'}:{label?:string}) {return <div className="loading-state" role="status"><LoaderCircle className="spin" size={27}/><span>{label}</span></div>;}
export function Modal({title,children,onClose,wide=false}:{title:string;children:ReactNode;onClose:()=>void;wide?:boolean}) {
 const ref=useRef<HTMLDialogElement>(null);
 useEffect(()=>{const dialog=ref.current!;dialog.showModal();return()=>dialog.close();},[]);
 return <dialog ref={ref} className={`modal ${wide?'modal-wide':''}`} onCancel={e=>{e.preventDefault();onClose();}} onClick={e=>{if(e.target===e.currentTarget)onClose();}}><div className="modal-header"><h2>{title}</h2><button className="icon-button" onClick={onClose} aria-label="بستن"><X size={21}/></button></div>{children}</dialog>;
}
export function EmptyState({title,subtitle,type='files',action}:{title:string;subtitle:string;type?:string;action?:ReactNode}) {
 return <div className="empty-state"><svg viewBox="0 0 240 180" aria-hidden="true"><ellipse cx="120" cy="156" rx="85" ry="10" fill="var(--empty-shadow)"/><path d="M42 54h57l15 16h83v76a9 9 0 0 1-9 9H51a9 9 0 0 1-9-9Z" fill="var(--empty-folder)"/><path d="M42 75h155l-11 71a10 10 0 0 1-10 9H61a10 10 0 0 1-10-9Z" fill="var(--empty-front)"/><rect x="82" y="27" width="80" height="106" rx="8" fill="var(--surface)" stroke="var(--line)" transform="rotate(7 122 80)"/><path d="M99 55h38M99 67h45M99 79h27" stroke="var(--empty-line)" strokeWidth="5" strokeLinecap="round"/><circle cx="164" cy="115" r="24" fill="var(--empty-badge)"/><path d={type==='trash'?'M156 108h16m-14 0 1 16h10l1-16m-10-4h6':type==='starred'?'m164 102 4 8 9 1-7 6 2 9-8-4-8 4 2-9-7-6 9-1Z':'M164 105v20m-10-10h20'} stroke="var(--empty-ink)" strokeWidth="2.5" fill="none" strokeLinecap="round" strokeLinejoin="round"/></svg><h2>{title}</h2><p>{subtitle}</p>{action}</div>;
}
export function SelectField({label,value,onChange,options}:{label?:string;value:string;onChange:(v:string)=>void;options:{value:string;label:string}[]}) {return <label className="select-field">{label&&<span>{label}</span>}<span className="select-wrap"><select value={value} onChange={e=>onChange(e.target.value)}>{options.map(o=><option key={o.value} value={o.value}>{o.label}</option>)}</select><ChevronDown size={16}/></span></label>;}
export function CheckBox({checked,onChange,label}:{checked:boolean;onChange:()=>void;label:string}) {return <button role="checkbox" aria-checked={checked} aria-label={label} className={`checkbox ${checked?'checked':''}`} onClick={e=>{e.stopPropagation();onChange();}}>{checked&&<Check size={14}/>}</button>;}
export function PreviewViewer({data,onSaved}:{data:PreviewData;onSaved?:(file:DriveFile)=>void}) {
 if(data.preview_kind==='image')return <img className="preview-image" src={data.content_url} alt={data.file.filename}/>;
 if(data.preview_kind==='pdf')return <iframe className="preview-pdf" title={data.file.filename} src={data.content_url} referrerPolicy="no-referrer"/>;
 if(data.preview_kind==='video')return <video className="preview-video" src={data.content_url} controls controlsList="nodownload" disablePictureInPicture preload="metadata" playsInline/>;
 if(data.preview_kind==='audio')return <div className="audio-preview"><FileAudio size={85} strokeWidth={1}/><h2>{data.file.filename}</h2><audio controls controlsList="nodownload" src={data.content_url} preload="metadata"/></div>;
 if(data.preview_kind==='text')return <div className="text-viewer">{data.truncated&&<p>نمایش ۲۵۶ کیلوبایت ابتدای فایل</p>}<pre dir="ltr">{data.text}</pre></div>;
 if(data.preview_kind==='office')return onSaved&&data.office_editor_available?<OfficeSuite key={data.file.id} data={data}/>:<OfficeEditor key={data.file.id} data={data} onSaved={onSaved}/>;
 return <div className="unsupported"><File size={70} strokeWidth={1}/><h2>پیش‌نمایش در دسترس نیست</h2><p>{data.download_url?"برای مشاهده این فرمت، فایل را دانلود کنید.":"پیش‌نمایش برای این فرمت در دسترس نیست."}</p>{data.download_url&&<a className="button filled" href={data.download_url}><Download size={18}/>دانلود فایل</a>}</div>;
}
interface OfficeConfiguration {api_url:string;config:Record<string,unknown>}
interface OfficeInstance {destroyEditor:()=>void}
type OfficeWindow=Window & {DocsAPI?:{DocEditor:new(id:string,config:Record<string,unknown>)=>OfficeInstance}};
const officeScripts=new Map<string,Promise<void>>();
function loadOfficeScript(url:string):Promise<void>{
 if((window as OfficeWindow).DocsAPI)return Promise.resolve();
 const cached=officeScripts.get(url);if(cached)return cached;
 const loading=new Promise<void>((resolve,reject)=>{
  const script=document.createElement('script');script.src=url;script.async=true;
  script.onload=()=>resolve();script.onerror=()=>{script.remove();officeScripts.delete(url);reject(new Error('بارگذاری ویرایشگر Office انجام نشد.'));};
  document.head.appendChild(script);
 });
 officeScripts.set(url,loading);return loading;
}
function OfficeSuite({data}:{data:PreviewData}){
 const [error,setError]=useState(''),[loading,setLoading]=useState(true);
 useEffect(()=>{
  let active=true;let editor:OfficeInstance|undefined;
  void api<OfficeConfiguration>(`/api/v1/objects/${data.file.id}/office-editor`).then(async({api_url,config})=>{
   await loadOfficeScript(api_url);
   if(!active)return;
   const constructor=(window as OfficeWindow).DocsAPI?.DocEditor;
   if(!constructor)throw new Error('ویرایشگر Office آماده نشد.');
   editor=new constructor('onlyoffice-editor',config);setLoading(false);
  }).catch((reason:Error)=>{if(active){setError(reason.message);setLoading(false);}});
  return()=>{active=false;editor?.destroyEditor();};
 },[data.file.id]);
 return <div className="office-suite">{loading&&<Spinner label="در حال باز کردن ویرایشگر Office…"/>}{error?<div className="unsupported"><FileText size={54}/><p>{error}</p><p>برای ویرایش می‌توانید فایل را دانلود کنید.</p></div>:<div id="onlyoffice-editor" className="office-suite-frame"/>}</div>;
}
function OfficeEditor({data,onSaved}:{data:PreviewData;onSaved?:(file:DriveFile)=>void}) {
 const [changes,setChanges]=useState<Record<string,string>>({}),[busy,setBusy]=useState(false),[error,setError]=useState('');
 if(data.office_error)return <div className="unsupported"><FileText size={54}/><p>{data.office_error}</p>{data.download_url&&<a href={data.download_url} className="button filled">دانلود فایل</a>}</div>;
 const sections=data.sections||[];
 async function save(){const edits=sections.flatMap(section=>section.items.filter(item=>changes[`${section.path}:${item.id}`]!==undefined&&changes[`${section.path}:${item.id}`]!==item.text).map(item=>({path:section.path,id:item.id,text:changes[`${section.path}:${item.id}`]})));if(!edits.length)return;setBusy(true);setError('');try{const file=await mutate<DriveFile>(`/api/v1/objects/${data.file.id}/office-copy`,'POST',{changes:edits});onSaved?.(file);}catch(e){setError((e as Error).message);}finally{setBusy(false);}}
 return <div className={`office-viewer office-${data.office_kind||'word'}`}><header><div><strong>{data.office_kind==='sheet'?'صفحه‌گسترده':data.office_kind==='slides'?'ارائه':'سند متنی'}</strong><span>ویرایش سریع · متن و سلول‌های موجود</span></div>{onSaved&&<button className="button filled" disabled={busy||!Object.keys(changes).length} onClick={()=>void save()}>{busy?'در حال ذخیره…':'ذخیره نسخه جدید'}</button>}</header>{onSaved&&!data.office_editor_available&&<div className="office-mode-notice" role="status"><strong>ویرایشگر کامل Office هنوز روی سرور فعال نیست.</strong><span>فعلاً فقط متن و سلول‌های موجود قابل ویرایش‌اند. برای ابزارهای کامل Word، Excel و PowerPoint، سرویس ONLYOFFICE باید در تنظیمات سرور راه‌اندازی شود.</span></div>}{error&&<p className="form-error" role="alert">{error}</p>}{onSaved&&<p className="helper">ویرایش‌ها در یک فایل جدید ذخیره می‌شوند. قالب‌بندی پیچیده را بعد از ذخیره بررسی کنید.</p>}{sections.map(section=><section key={section.path}><h2>{section.title}</h2><div className="office-items">{section.items.length?section.items.map(item=><label key={item.id} className="office-item"><small>{data.office_kind==='sheet'?item.id:''}</small>{onSaved?<textarea rows={data.office_kind==='sheet'?1:Math.min(5,Math.max(2,Math.ceil(item.text.length/80)))} value={changes[`${section.path}:${item.id}`]??item.text} onChange={event=>setChanges(previous=>({...previous,[`${section.path}:${item.id}`]:event.target.value}))}/>:<p dir="auto">{item.text}</p>}</label>):<p className="helper">متنی برای نمایش پیدا نشد.</p>}</div></section>)}</div>;
}
export function PreviewOverlay({file,onClose,onDetails,onShare,onSaved}:{file:DriveFile;onClose:()=>void;onDetails:()=>void;onShare:()=>void;onSaved:(file:DriveFile)=>void}) {
 const [data,setData]=useState<PreviewData|null>(null),[error,setError]=useState('');
 const root=useRef<HTMLDivElement>(null);
 useEffect(()=>{let alive=true;api<PreviewData>(`/api/v1/console/objects/${file.id}/preview`).then(d=>{if(alive)setData({...d,download_url:`/files/${file.id}/download`});}).catch(e=>{if(alive)setError(e.message);});return()=>{alive=false;};},[file.id]);
 useEffect(()=>{root.current?.querySelector<HTMLButtonElement>('button')?.focus();},[]);
 useEffect(()=>{const handler=(e:KeyboardEvent)=>{if(document.querySelector('dialog[open]'))return;if(e.key==='Escape')onClose();if(e.key==='Tab'){const elements=Array.from(document.querySelectorAll<HTMLElement>('.preview-overlay button:not([disabled]),.preview-overlay a[href],.preview-overlay iframe,.preview-overlay video,.preview-overlay audio,.details-drawer button'));if(!elements.length)return;const first=elements[0],last=elements[elements.length-1];if(e.shiftKey&&document.activeElement===first){e.preventDefault();last.focus();}else if(!e.shiftKey&&document.activeElement===last){e.preventDefault();first.focus();}}};window.addEventListener('keydown',handler);return()=>window.removeEventListener('keydown',handler);},[onClose]);
 return <div ref={root} className={`preview-overlay ${data?.preview_kind==='office'&&data.office_editor_available?'office-full':''}`} role="dialog" aria-modal="true" aria-label={`پیش‌نمایش ${file.filename}`}><header><div><button className="icon-button" onClick={onClose} aria-label="بستن پیش‌نمایش"><X/></button><FileIcon name={file.filename}/><strong>{file.filename}</strong>{data?.preview_kind==='office'&&data.office_editor_available&&<span className="office-save-hint">ذخیرهٔ خودکار · نسخهٔ ویرایش‌شده پس از بستن در پوشه ظاهر می‌شود</span>}</div><div><button onClick={onShare}>اشتراک‌گذاری</button><button onClick={onDetails}>جزئیات</button><a className="icon-button" href={`/files/${file.id}/download`} aria-label="دانلود"><Download/></a></div></header><main>{error?<div className="unsupported"><p>{error}</p></div>:data?<PreviewViewer data={data} onSaved={onSaved}/>:<Spinner label="در حال آماده‌سازی پیش‌نمایش…"/>}</main></div>;
}
export function FolderIcon({size:dimension=22}:{size?:number}){return <Folder size={dimension} fill="currentColor" strokeWidth={.8} className="folder-icon"/>;}
export function FileSize({value}:{value:number}) {return <bdi>{size(value)}</bdi>;}
