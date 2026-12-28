import type { DriveFile } from './types';
export function size(value:number=0) { const units=['B','KB','MB','GB','TB'];let i=0;while(value>=1024&&i<4){value/=1024;i++;}return `${new Intl.NumberFormat('en',{maximumFractionDigits:i?1:0}).format(value)} ${units[i]}`; }
export function date(value:string|null) { if(!value)return '—';return new Intl.DateTimeFormat('fa-IR',{day:'numeric',month:'short',year:'numeric'}).format(new Date(value)); }
export function kind(filename:string) { const ext=filename.split('.').pop()?.toLowerCase()||'';
 if(['png','jpg','jpeg','gif','webp','avif','bmp','ico'].includes(ext))return 'image';
 if(['mp4','webm','ogv','mov'].includes(ext))return 'video';
 if(['mp3','wav','ogg','m4a','aac','flac','opus'].includes(ext))return 'audio';
 if(ext==='pdf')return 'pdf';
 if(['docx','xlsx','pptx'].includes(ext))return 'office';
 if(['txt','md','csv','log','json','xml','yaml','yml','toml','ini','conf','py','js','ts','jsx','tsx','css','html','htm','svg','sh','sql','env','rst'].includes(ext))return 'text';
 return 'file';
}
export const filePrefix = (file:DriveFile) => file.key.includes('/')?file.key.slice(0,file.key.lastIndexOf('/')+1):'';
export const folderUrl = (bucket:string,prefix='') => `/drive/folders/${bucket}${prefix?'?'+new URLSearchParams({prefix}):''}`;
export function saveSetting(key:string,value:string) { try{localStorage.setItem(`telehost.${key}`,value);}catch{/* private mode */} }
export function setting(key:string,fallback:string) { try{return localStorage.getItem(`telehost.${key}`)||fallback;}catch{return fallback;} }
export function selectionRange(ids:string[],selected:Set<string>,clicked:string,anchor:string|null,shift:boolean,toggle:boolean) {
 if(shift&&anchor&&ids.includes(anchor)){const a=ids.indexOf(anchor),b=ids.indexOf(clicked);return new Set(ids.slice(Math.min(a,b),Math.max(a,b)+1));}
 if(toggle){const next=new Set(selected);if(next.has(clicked))next.delete(clicked);else next.add(clicked);return next;}
 return new Set([clicked]);
}
