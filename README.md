# Telehost

ذخیره‌سازی فایل روی تلگرام با FastAPI، aiohttp، Tortoise ORM و MySQL. این پروژه API شبیه object storage دارد؛ سازگاری با پروتکل S3 یا boto3 هنوز پیاده نشده است.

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

با BotFather ربات بسازید و توکن را در `TELEGRAM_BOT_TOKEN` قرار دهید. برای چت شخصی ابتدا ربات را Start کنید و شناسه عددی خود را در `TELEGRAM_CHAT_ID` بگذارید. برای کانال، ربات باید اجازه ارسال داشته باشد؛ شناسه کانال یا نام عمومی آن مانند `@my_storage_channel` قابل استفاده است. فایل‌ها در چت این ربات ذخیره می‌شوند؛ Saved Messages حساب شخصی با Bot API قابل استفاده نیست.

`API_KEY` یک رمز تصادفی طولانی برای دسترسی به API است. همه endpointها، از جمله لینک دانلود، به هدر `Authorization: Bearer ...` نیاز دارند. برای استفاده چندکاربره مستقل باید احراز هویت کاربر و مالکیت فایل اضافه شود؛ نسخه فعلی یک فضای مشترک دارد.

`PUBLIC_BASE_URL` را آدرس واقعی سرویس قرار دهید. لینک ذخیره‌شده در MySQL متعلق به این سرویس است و توکن تلگرام را افشا نمی‌کند. آدرس مستقیم فایل تلگرام ذخیره نمی‌شود چون موقت است؛ هنگام هر دانلود `getFile` دوباره فراخوانی می‌شود.

## پروکسی HTTP

برای عبور آپلود و دانلود تلگرام از HTTP CONNECT proxy:

```dotenv
TELEGRAM_PROXY_URL=http://127.0.0.1:8080
# یا با احراز هویت:
# TELEGRAM_PROXY_URL=http://username:password@proxy.example.com:8080
```

کاراکترهای ویژه نام کاربری و رمز را URL-encode کنید. خالی نگذاشتن متغیر و حذف آن یعنی اتصال مستقیم؛ برای حالت مستقیم خط متغیر را حذف کنید. این تنظیم برای پروکسی HTTP/HTTPS است؛ لینک `tg://proxy` و پروکسی MTProto با aiohttp/Bot API کار نمی‌کنند و در این نسخه پشتیبانی نمی‌شوند.

## آپلود

```bash
curl -X POST http://localhost:8000/api/v1/objects \
  -H 'Authorization: Bearer YOUR_API_KEY' \
  -F 'file=@./report.pdf' \
  -F 'prefix=documents/2026' \
  -F 'name=invoice.pdf'
```

`prefix` و `name` اختیاری هستند. کلید مثال بالا `documents/2026/invoice.pdf` است. نام سفارشی کامل است؛ پسوند خودکار اضافه نمی‌شود. prefix یک ساختار منطقی در دیتابیس است، نه پوشه واقعی تلگرام. کلید تکراری خطای 409 می‌دهد و فایل قبلی بازنویسی نمی‌شود.

پاسخ شامل `id`، `key`، `filename`، `size`، `sha256`، `download_url` و زمان ایجاد است.

## دانلود با لینک

```bash
curl -X POST http://localhost:8000/api/v1/downloads \
  -H 'Authorization: Bearer YOUR_API_KEY' \
  -H 'Content-Type: application/json' \
  -d '{"url":"http://localhost:8000/api/v1/objects/OBJECT_UUID/content"}' \
  -o downloaded.pdf
```

همچنین می‌توان مستقیم `download_url` را با همان هدر احراز هویت GET کرد. تنها لینک‌های همین سرویس پذیرفته می‌شوند؛ لینک عمومی دلخواه یا لینک پیام `t.me` پشتیبانی نمی‌شود.

```bash
# فهرست فایل‌ها با فیلتر prefix و صفحه‌بندی
curl 'http://localhost:8000/api/v1/objects?prefix=documents/&limit=100&offset=0' \
  -H 'Authorization: Bearer YOUR_API_KEY'
# اطلاعات یک فایل
curl http://localhost:8000/api/v1/objects/OBJECT_UUID \
  -H 'Authorization: Bearer YOUR_API_KEY'
```

## محدودیت‌ها و توسعه

Bot API عمومی دانلود تا ۲۰ مگابایت را پشتیبانی می‌کند، بنابراین سقف برنامه ۲۰٬۰۰۰٬۰۰۰ بایت است؛ `MAX_FILE_BYTES` می‌تواند کمتر شود. برای فایل‌های بزرگ‌تر نیاز به بک‌اند دیگری مانند Local Bot API یا MTProto و تنظیمات متناسب است. مرجع: https://core.telegram.org/bots/api#getfile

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

Compose از MySQL موجود روی میزبان استفاده می‌کند و سرور دیتابیس جدید نمی‌سازد. `DOCKER_DATABASE_URL` برای اتصال کانتینر به `host.docker.internal` تنظیم می‌شود؛ `localhost` داخل کانتینر به خود کانتینر اشاره می‌کند. MySQL باید اتصال از شبکه Docker و دسترسی کاربر از آن میزبان را بپذیرد. پورت برنامه روی `127.0.0.1:8000` منتشر می‌شود. اگر پروکسی روی میزبان اجرا می‌شود، hostname پروکسی داخل کانتینر هم باید `host.docker.internal` باشد.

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
