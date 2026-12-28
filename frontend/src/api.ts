let csrf = '';
export const setCsrf = (value:string) => { csrf=value; };
const translations:Record<string,string> = {
 'Invalid username or password':'نام کاربری یا رمز عبور درست نیست.',
 'Account is awaiting approval, rejected, or suspended':'حساب شما هنوز تأیید نشده یا دسترسی آن غیرفعال است.',
 'Username already exists':'این نام کاربری قبلاً ثبت شده است.',
 'Object key already exists':'فایلی با این نام در این مسیر وجود دارد.',
 'Bucket name already exists':'یک باکت با این نام وجود دارد.',
 'Bucket not found':'باکت پیدا نشد.', 'Object not found':'فایل پیدا نشد.', 'File not found':'فایل پیدا نشد.',
 'Only empty buckets can be deleted':'باکت خالی نیست. ابتدا فایل‌های آن را حذف کنید.',
 'Only empty folders can be deleted':'پوشه خالی نیست. ابتدا فایل‌های آن را به سطل زباله منتقل و سپس حذف نهایی کنید.',
 'Folder already exists':'این پوشه از قبل وجود دارد.', 'Destination folder already exists':'پوشه مقصد از قبل وجود دارد.',
 'Invalid prefix':'مسیر پوشه معتبر نیست.', 'Invalid filename':'نام فایل معتبر نیست.',
 'Object key is too long':'نام یا مسیر فایل بیش از حد طولانی است.',
 'Invalid, expired, or revoked share link':'لینک معتبر نیست، منقضی شده یا دسترسی آن لغو شده است.',
 'Object deletion is pending':'حذف این فایل هنوز کامل نشده است.',
 'Preview is unavailable for this format; use a download link':'این فرمت پیش‌نمایش ندارد. لینک دانلود بسازید.',
 'Administrator access required':'این بخش فقط برای مدیر در دسترس است.',
 'Invalid form token; reload the page':'نشست صفحه منقضی شده است. صفحه را تازه‌سازی کنید.',
};
export class ApiError extends Error { status:number; constructor(message:string,status:number) { super(message);this.status=status; } }
async function parseError(response:Response) {
 let detail:unknown; try { detail=(await response.json()).detail; } catch { detail=null; }
 if (response.headers.get('x-deletion-state')==='destination-required') return 'مقصد حذف فایل قدیمی ثبت نشده است. مدیر باید چت اصلی را در تنظیمات مشخص کند.';
 if (response.headers.get('x-deletion-state')==='pending') return 'پاک‌سازی در پیام‌رسان کامل نشد. برای تکمیل حذف دوباره تلاش کنید.';
 if (Array.isArray(detail)) return 'مقادیر واردشده معتبر نیستند. نام‌ها و محدودیت طول ورودی را بررسی کنید.';
 if (typeof detail==='string') return translations[detail] || (response.status>=500?'ارتباط با سرویس ذخیره‌سازی ناموفق بود. دوباره تلاش کنید.':detail);
 return 'در انجام درخواست خطایی رخ داد. دوباره تلاش کنید.';
}
export async function api<T>(url:string, options:RequestInit={}):Promise<T> {
 const headers = new Headers(options.headers);
 if (options.body && !(options.body instanceof FormData)) headers.set('Content-Type','application/json');
 if (options.method && !['GET','HEAD'].includes(options.method)) headers.set('X-CSRF-Token',csrf);
 const response = await fetch(url,{...options,headers,credentials:'same-origin'});
 if (!response.ok) {
  if (response.status===401 && !url.includes('/session')) window.dispatchEvent(new Event('session-expired'));
  throw new ApiError(await parseError(response),response.status);
 }
 if (response.status===204) return undefined as T;
 return response.json();
}
export const mutate = <T>(url:string,method:string,body?:unknown) => api<T>(url,{method,body:body===undefined?undefined:JSON.stringify(body)});
export function upload(file:File,bucket:string,prefix:string,onProgress:(value:number)=>void,onStart:(xhr:XMLHttpRequest)=>void):Promise<void> {
 return new Promise((resolve,reject)=>{
  const xhr=new XMLHttpRequest();onStart(xhr);
  xhr.open('POST','/api/v1/objects');xhr.setRequestHeader('X-CSRF-Token',csrf);
  xhr.upload.onprogress = e => { if(e.lengthComputable) onProgress(Math.round(e.loaded/e.total*100)); };
  xhr.onload = async () => { if(xhr.status>=200&&xhr.status<300) resolve(); else { let message='آپلود ناموفق بود.';try { const data=JSON.parse(xhr.responseText);message=translations[data.detail]||data.detail||message; }catch{ /* response may not be JSON */ } reject(new Error(typeof message==='string'?message:'فایل یا مسیر آن معتبر نیست.')); } };
  xhr.onerror=()=>reject(new Error('ارتباط هنگام آپلود قطع شد.'));
  xhr.onabort=()=>reject(new DOMException('آپلود لغو شد.','AbortError'));
  const form=new FormData();form.append('file',file);form.append('bucket_id',bucket);form.append('prefix',prefix);form.append('visibility','private');xhr.send(form);
 });
}
