export type Theme = 'light'|'dark'|'system';
export interface User { id:string; username:string; status:string; is_admin:boolean; created_at:string }
export interface Bucket { id:string; name:string; created_at:string }
export interface DriveFile { id:string; bucket_id:string; key:string; filename:string; content_type:string; size:number; sha256:string; created_at:string; opened_at:string|null; visibility:'public'|'private'; public_access:'download'|'preview'; starred:boolean; trashed_at:string|null; deleting:boolean; public_url:string|null; download_url:string }
export interface DriveFolder { name:string; prefix:string; files:number; size:number }
export interface Items { files:DriveFile[]; folders:DriveFolder[]; total:number; has_more:boolean; bucket:Bucket|null; crumbs:{name:string;prefix:string}[] }
export interface Summary { files:number; volume:number; trash:number; buckets:number; pending_users:number; max_file_bytes:number }
export interface Bootstrap { csrf:string; user:User|null; max_file_bytes:number; theme:string }
export interface PreviewData { file:Pick<DriveFile,'id'|'filename'|'size'>; preview_kind:'image'|'audio'|'video'|'pdf'|'text'|'office'|null; content_url:string; text:string; truncated:boolean; download_url?:string|null; office_kind?:'word'|'sheet'|'slides'; office_error?:string; office_editor_available?:boolean; sections?:{path:string;title:string;items:{id:string;text:string}[]}[] }
export type View = 'home'|'drive'|'recent'|'starred'|'shared'|'trash'|'storage'|'search'|'analytics'|'users';
export interface Entry { id:string; type:'file'|'folder'|'bucket'; file?:DriveFile; folder?:DriveFolder; bucket?:Bucket; name:string }
export interface UploadJob { id:string; name:string; progress:number; status:'queued'|'uploading'|'processing'|'done'|'error'|'cancelled'; error?:string; xhr?:XMLHttpRequest }
