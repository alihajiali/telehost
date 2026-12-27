# Telehost

ذخیره‌سازی فایل روی تلگرام یا بله با FastAPI، aiohttp، Tortoise ORM و MySQL. این پروژه API شبیه object storage دارد؛ سازگاری با پروتکل S3 یا boto3 هنوز پیاده نشده است.

## راه‌اندازی

Python 3.9 یا جدیدتر:

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
# مقادیر .env را ویرایش کنید
python3 main.py
```

مستندات تعاملی: http://localhost:8000/docs

با BotFather ربات بسازید و توکن را در `BOT_TOKEN` قرار دهید. برای چت شخصی ابتدا ربات را Start کنید و شناسه عددی خود را در `CHAT_ID` بگذارید. برای کانال، ربات باید اجازه ارسال داشته باشد؛ شناسه کانال یا نام عمومی آن مانند `@my_storage_channel` قابل استفاده است. فایل‌ها در چت این ربات ذخیره می‌شوند؛ Saved Messages حساب شخصی با Bot API قابل استفاده نیست.

احراز هویت با نام کاربری، رمز عبور و توکن دریافتی از لاگین انجام می‌شود. ثبت‌نام جدید منتظر تأیید ادمین می‌ماند. `API_KEY` قدیمی دیگر پذیرفته نمی‌شود. همه endpointهای فایل به هدر `Authorization: Bearer ACCESS_TOKEN` نیاز دارند و فایل‌های هر کاربر فقط برای خودش قابل مشاهده و دانلود هستند؛ نام یکسان در حساب‌های مختلف مجاز است.

`PUBLIC_BASE_URL` را آدرس واقعی سرویس قرار دهید. لینک ذخیره‌شده در MySQL متعلق به این سرویس است و توکن تلگرام را افشا نمی‌کند. آدرس مستقیم فایل تلگرام ذخیره نمی‌شود چون موقت است؛ هنگام هر دانلود `getFile` دوباره فراخوانی می‌شود.

## انتخاب بین تلگرام و بله

مقصد آپلود فایل‌های جدید با یک متغیر انتخاب می‌شود؛ پیش‌فرض سازگار با نسخه‌های قبلی `telegram` است:

```dotenv
STORAGE_BACKEND=telegram
# یا:
# STORAGE_BACKEND=bale
```

متغیرهای بات برای هر دو پیام‌رسان مشترک‌اند: `BOT_TOKEN`، `CHAT_ID` و در صورت نیاز `BOT_PROXY_URL`. هنگام تغییر مقصد، `STORAGE_BACKEND` را تغییر دهید و توکن و چت‌آیدی همان پیام‌رسان را در متغیرهای مشترک قرار دهید. توکن و chat ID واقعی تلگرام و بله مستقل‌اند؛ توکن تلگرام روی بله کار نمی‌کند.

نمونه `.env` برای بله:

```dotenv
STORAGE_BACKEND=bale
BOT_TOKEN=YOUR_BALE_BOT_TOKEN
CHAT_ID=YOUR_BALE_CHAT_ID
# BOT_PROXY_URL=http://proxy.example.com:8080
```

برای تلگرام `STORAGE_BACKEND=telegram` و اطلاعات بات تلگرام را در همان نام‌های مشترک بگذارید. برای بله با `@botfather` در بله بازو بسازید و حساب مقصد ابتدا بازو را Start کند، یا بازو اجازه ارسال در کانال مقصد داشته باشد. سایر متغیرهای دیتابیس، ادمین و `PUBLIC_BASE_URL` همان مقادیر قبلی هستند. پس از تغییر محیط:

```bash
docker compose up -d --force-recreate
```

نام بک‌اند در متادیتای هر فایل ذخیره و در پاسخ API با فیلد `backend` برگردانده می‌شود. تغییر متغیر انتخابگر فقط مقصد آپلودهای جدید را عوض می‌کند و فایل‌ها خودکار منتقل نمی‌شوند. دانلود هر فایل از بک‌اند ثبت‌شده خودش انجام می‌شود. اگر تنها اطلاعات مشترک مقصد جدید تنظیم شده باشند، دانلود فایل‌های پیام‌رسان قبلی خطای 503 می‌دهد؛ با بازگشت به تنظیمات قبلی، دوباره قابل دانلودند. برای دسترسی هم‌زمان اختیاری به فایل‌های قبلی، می‌توان اطلاعات پیام‌رسان غیرفعال را در متغیرهای قدیمی `TELEGRAM_BOT_TOKEN`، `TELEGRAM_CHAT_ID` و `TELEGRAM_PROXY_URL` یا معادل‌های `BALE_...` نگه داشت. بک‌اند فعال همیشه از متغیرهای مشترک استفاده می‌کند و به تنظیمات پیام‌رسان دیگری fallback ندارد. اطلاعات کاربران، توکن‌های لاگین، prefix و نام سفارشی با تغییر بک‌اند عوض نمی‌شوند.

اتصال بله از `https://tapi.bale.ai` و اتصال تلگرام از `https://api.telegram.org` انجام می‌شود. هر دو از `sendDocument`، `getFile` و `deleteMessage` با aiohttp استفاده می‌کنند. لینک مستقیم فایل هنگام دانلود دوباره دریافت می‌شود. مرجع بله: https://docs.bale.ai/

## پروکسی HTTP

برای عبور آپلود و دانلود پیام‌رسان انتخاب‌شده از HTTP CONNECT proxy، متغیر مشترک `BOT_PROXY_URL` را تنظیم کنید:

```dotenv
BOT_PROXY_URL=http://127.0.0.1:8080
# یا با احراز هویت:
# BOT_PROXY_URL=http://username:password@proxy.example.com:8080
```

کاراکترهای ویژه نام کاربری و رمز را URL-encode کنید. خالی نگذاشتن متغیر و حذف آن یعنی اتصال مستقیم؛ برای حالت مستقیم خط متغیر را حذف کنید. این تنظیم برای پروکسی HTTP/HTTPS است؛ لینک `tg://proxy` و پروکسی MTProto با aiohttp/Bot API کار نمی‌کنند و در این نسخه پشتیبانی نمی‌شوند.

## آپلود

```bash
curl -X POST http://localhost:8000/api/v1/objects \
  -H 'Authorization: Bearer YOUR_ACCESS_TOKEN' \
  -F 'file=@./report.pdf' \
  -F 'prefix=documents/2026' \
  -F 'name=invoice.pdf'
```

`prefix` و `name` اختیاری هستند. کلید مثال بالا `documents/2026/invoice.pdf` است. نام سفارشی کامل است؛ پسوند خودکار اضافه نمی‌شود. prefix یک ساختار منطقی در دیتابیس است، نه پوشه واقعی تلگرام. کلید تکراری خطای 409 می‌دهد و فایل قبلی بازنویسی نمی‌شود.

پاسخ شامل `id`، `backend`، `key`، `filename`، `size`، `sha256`، `download_url` و زمان ایجاد است.

## دانلود با لینک

```bash
curl -X POST http://localhost:8000/api/v1/downloads \
  -H 'Authorization: Bearer YOUR_ACCESS_TOKEN' \
  -H 'Content-Type: application/json' \
  -d '{"url":"http://localhost:8000/api/v1/objects/OBJECT_UUID/content"}' \
  -o downloaded.pdf
```

همچنین می‌توان مستقیم `download_url` را با همان هدر احراز هویت GET کرد. تنها لینک‌های همین سرویس پذیرفته می‌شوند؛ لینک عمومی دلخواه یا لینک پیام `t.me` پشتیبانی نمی‌شود.

```bash
# فهرست فایل‌ها با فیلتر prefix و صفحه‌بندی
curl 'http://localhost:8000/api/v1/objects?prefix=documents/&limit=100&offset=0' \
  -H 'Authorization: Bearer YOUR_ACCESS_TOKEN'
# اطلاعات یک فایل
curl http://localhost:8000/api/v1/objects/OBJECT_UUID \
  -H 'Authorization: Bearer YOUR_ACCESS_TOKEN'
```

## محدودیت‌ها و توسعه

Bot API عمومی تلگرام و API بازوی بله دانلود تا ۲۰ مگابایت را پشتیبانی می‌کنند، بنابراین سقف برنامه ۲۰٬۰۰۰٬۰۰۰ بایت است؛ `MAX_FILE_BYTES` می‌تواند کمتر شود. برای فایل‌های بزرگ‌تر نیاز به بک‌اند دیگری مانند Local Bot API یا MTProto و تنظیمات متناسب است. مرجع: https://core.telegram.org/bots/api#getfile

فایل‌های آپلودی ابتدا توسط multipart parser دریافت می‌شوند؛ محدودیت تابع آپلود بعد از دریافت multipart بررسی می‌شود. در استقرار عمومی سقف request body را در reverse proxy نیز تنظیم کنید. دانلود ابتدا در فایل موقت با آستانه حافظه ۱ مگابایت ذخیره، اندازه و SHA-256 بررسی، سپس به کاربر ارسال می‌شود. فضای دیسک متناسب با دانلودهای هم‌زمان لازم است.

رابط `StorageBackend` در `app/storage/base.py` از روتر جداست و برای افزودن بک‌اند جدید قابل پیاده‌سازی است. متادیتا در `app/models.py` و endpointها در `app/api/objects.py` هستند. مواردی مانند bucket، versioning، multipart upload، دسترسی چندکاربره و امضای S3 مراحل بعدی هستند.

جدول‌ها در اولین اجرا ساخته می‌شوند؛ `generate_schemas` جایگزین migration برای تغییر ستون‌های نسخه‌های آینده نیست. MySQL و دسترسی به چت تلگرام هر دو لازم‌اند؛ از دیتابیس نسخه پشتیبان بگیرید. اگر ثبت دیتابیس بعد از آپلود شکست بخورد، برنامه تلاش می‌کند پیام تلگرام را حذف کند؛ قطع فرایند یا شکست حذف ممکن است فایل بدون رکورد باقی بگذارد.

## MySQL و Docker

`DATABASE_URL` در `.env` برای اجرای مستقیم تنظیم شده است. دیتابیس `telehost` باید وجود داشته باشد و کاربر مجوز ساخت جدول، خواندن و نوشتن داشته باشد. برنامه جدول‌ها را در شروع ایجاد می‌کند. اطلاعات SQLite قبلی خودکار منتقل نمی‌شوند؛ فایل SQLite قبلی حذف نشده است.

درایور MySQL با `pip install -r requirements.txt` نصب می‌شود. کلید فایل حداکثر ۷۰۰ کاراکتر است تا unique index با utf8mb4 در MySQL قابل ایجاد باشد.

```bash
docker compose pull
docker compose up -d
docker compose logs -f app
```

Compose از MySQL موجود روی میزبان استفاده می‌کند و سرور دیتابیس جدید نمی‌سازد. `DOCKER_DATABASE_URL` برای اتصال کانتینر به `host.docker.internal` تنظیم می‌شود؛ `localhost` داخل کانتینر به خود کانتینر اشاره می‌کند. MySQL باید اتصال از شبکه Docker و دسترسی کاربر از آن میزبان را بپذیرد. پورت برنامه با `HTTP_PORT` انتخاب می‌شود و پیش‌فرض روی پورت `8030` میزبان منتشر می‌شود. پورت داخل کانتینر `8000` است. اگر پروکسی روی میزبان اجرا می‌شود، hostname پروکسی داخل کانتینر هم باید `host.docker.internal` باشد.

`/health` اتصال دیتابیس را بررسی می‌کند. `.env` در Git و context بیلد Docker قرار نمی‌گیرد و ایمیج با کاربر غیر root اجرا می‌شود.

## GitHub Actions و GHCR

با push روی `main`، workflow بدون اجرای تست ایمیج را بیلد و با تگ‌های `latest` و `sha-<commit>` در `ghcr.io/alihajiali/telehost` منتشر می‌کند. Pull request فقط بیلد می‌شود و انتشار ندارد. اجرای دستی روی `main` هم انتشار انجام می‌دهد.

Compose ایمیج `ghcr.io/alihajiali/telehost:latest` را دریافت می‌کند و بیلد محلی ندارد. برای به‌روزرسانی:

```bash
docker compose pull
docker compose up -d
```

انتشار با `GITHUB_TOKEN` و مجوز `packages: write` انجام می‌شود و نیازی به ذخیره توکن جداگانه در Secrets ندارد. اگر تنظیمات سازمان یا مخزن مجوز نوشتن پکیج را محدود کرده باشند، باید آن دسترسی فعال شود.

پس از اولین انتشار، برای دریافت بدون ورود به حساب، visibility پکیج را در GitHub Packages روی Public بگذارید. برای پکیج Private، ابتدا با توکن دارای `read:packages` وارد شوید:

```bash
echo "$GHCR_TOKEN" | docker login ghcr.io -u alihajiali --password-stdin
```


## مدیریت کاربران و لاگین

در اولین راه‌اندازی نسخه جدید، این متغیرها را در `.env` یا بخش `environment` کامپوز سرور اضافه کنید:

```yaml
ADMIN_USERNAME: "admin"
ADMIN_PASSWORD: "REPLACE_WITH_A_STRONG_PASSWORD"
JWT_SECRET_KEY: "REPLACE_WITH_A_RANDOM_SECRET_AT_LEAST_32_CHARACTERS"
ACCESS_TOKEN_EXPIRE_MINUTES: "1440"
```

رمز ادمین و رمز کاربران باید ۱۲ تا ۱۲۸ کاراکتر باشد. نام کاربری شامل حروف انگلیسی، عدد یا underscore است و بدون حساسیت به بزرگی حروف ذخیره می‌شود. ادمین اولیه خودکار ساخته و تأیید می‌شود. `ADMIN_PASSWORD` فقط برای ساخت اولین ادمین مصرف می‌شود؛ تغییر این متغیر رمز ادمین موجود را عوض نمی‌کند و بعد از ساخت می‌توان آن را از محیط حذف کرد. حساب ادمین از API ثبت‌نام عمومی ساخته نمی‌شود.

در ارتقای MySQL، جدول کاربران، ستون مالک فایل و unique index ترکیبی مالک/کلید خودکار ایجاد می‌شوند. فایل‌های قبلی بدون مالک به اولین ادمین اختصاص می‌یابند؛ ID و لینکشان عوض نمی‌شود و دانلودشان به توکن همان ادمین نیاز دارد. قبل از ارتقا از دیتابیس نسخه پشتیبان بگیرید؛ کاربر MySQL برای این مرحله به مجوز `ALTER` نیاز دارد. اولین راه‌اندازی ارتقا را با یک نمونه برنامه انجام دهید. این ارتقا برای دیتابیس MySQL موجود پیاده شده است.

ثبت‌نام عمومی؛ خروجی وضعیت `pending` دارد و هیچ توکنی صادر نمی‌شود:

```bash
curl -X POST https://telehost.borna-dev.ir/api/v1/auth/register \
  -H 'Content-Type: application/json' \
  -d '{"username":"alice","password":"REPLACE_WITH_A_STRONG_PASSWORD"}'
```

ورود ادمین یا کاربر تأییدشده با JSON ساده:

```bash
curl -X POST https://telehost.borna-dev.ir/api/v1/auth/login \
  -H 'Content-Type: application/json' \
  -d '{"username":"admin","password":"REPLACE_WITH_A_STRONG_PASSWORD"}'
```

پاسخ شامل `access_token`، `token_type: bearer` و `expires_in` برحسب ثانیه است. پیش‌فرض انقضا ۲۴ ساعت است. توکن JWT استاندارد با الگوریتم HS256 است و شامل `sub`، `iat`، `exp`، `iss`، `aud` و نسخه توکن کاربر است. توکن در دیتابیس ذخیره نمی‌شود؛ امضا و تاریخ انقضا بررسی می‌شوند و وضعیت تأیید و نسخه توکن از حساب کاربر خوانده می‌شود. رمزها همچنان با Argon2 هش می‌شوند. کاربران pending، rejected و suspended امکان ورود ندارند. برای ورود در Swagger، ابتدا `/api/v1/auth/login` را با username و password اجرا کنید، سپس دکمه Authorize را بزنید و مقدار `access_token` را وارد کنید. فرم OAuth2 و client_id یا client_secret وجود ندارد.

فهرست کاربران منتظر تأیید، فقط با توکن ادمین:

```bash
curl 'https://telehost.borna-dev.ir/api/v1/admin/users?status=pending' \
  -H 'Authorization: Bearer ADMIN_ACCESS_TOKEN'
```

تأیید کاربر:

```bash
curl -X PATCH https://telehost.borna-dev.ir/api/v1/admin/users/USER_UUID/status \
  -H 'Authorization: Bearer ADMIN_ACCESS_TOKEN' \
  -H 'Content-Type: application/json' \
  -d '{"status":"approved"}'
```

برای رد یا تعلیق، مقدار `status` را `rejected` یا `suspended` بگذارید. تغییر وضعیت، همه JWTهای قبلی آن کاربر را باطل می‌کند؛ بعد از تأیید مجدد باید دوباره لاگین کند. این endpoint وضعیت حساب‌های ادمین را تغییر نمی‌دهد.

`GET /api/v1/auth/me` مشخصات حساب واردشده را برمی‌گرداند. `POST /api/v1/auth/logout` همه JWTهای فعال حساب را باطل می‌کند؛ پس از خروج در هر دستگاه باید دوباره وارد شوید. هر دو به Bearer token نیاز دارند. برای محدود کردن تعداد درخواست‌های ثبت‌نام و لاگین، rate limit را در reverse proxy تنظیم کنید.


### تنظیم JWT و ارتقای نسخه قبلی

`JWT_SECRET_KEY` الزامی است و باید یک مقدار تصادفی و ثابت با حداقل ۳۲ کاراکتر باشد؛ همه نمونه‌های برنامه باید همین مقدار را داشته باشند. تولید مقدار مناسب:

```bash
openssl rand -hex 32
```

خروجی را در `.env` با نام `JWT_SECRET_KEY` یا در `environment` کامپوز قرار دهید. تغییر آن همه JWTهای قبلی را نامعتبر می‌کند. الگوریتم امضا ثابت و `HS256` است و از محتوای توکن انتخاب نمی‌شود. اطلاعات حساس، از جمله رمز عبور، داخل JWT قرار نمی‌گیرد.

در ارتقا به JWT، ستون `token_version` خودکار به کاربران MySQL اضافه می‌شود. جدول قدیمی `access_tokens` در صورت وجود دست‌نخورده باقی می‌ماند اما برنامه دیگر آن را نمی‌خواند و در آن نمی‌نویسد. توکن‌های قدیمی دیگر پذیرفته نمی‌شوند؛ کاربران باید با endpoint لاگین JSON دوباره وارد شوند. کاربران، رمزهای هش‌شده و فایل‌های قبلی حفظ می‌شوند.
