export class ApiError extends Error {
  status: number;
  code?: string;
  constructor(status: number, message: string, code?: string) {
    super(message);
    this.status = status;
    this.code = code;
  }
}

export async function apiFetch<T>(path: string, init: RequestInit = {}): Promise<T> {
  const method = (init.method ?? "GET").toUpperCase();
  const headers = new Headers(init.headers ?? {});
  if (method !== "GET" && method !== "HEAD") {
    headers.set("X-Requested-With", "SelfHostNAS");
    if (!headers.has("Content-Type") && init.body) {
      headers.set("Content-Type", "application/json");
    }
  }

  const fa = document.documentElement.lang === "fa";
  const readOnly = method === "GET" || method === "HEAD";
  const unknownOutcome = () => new ApiError(0, fa
    ? "پاسخ عملیات دریافت نشد؛ ممکن است درخواست انجام شده باشد. پیش از تکرار، وضعیت و گزارش عملیات را بررسی کنید."
    : "The operation's response was not received; the request may have taken effect. Check operation status and history before trying again.", "request_outcome_unknown");
  let res: Response;
  try {
    res = await fetch(path, {
      ...init,
      headers,
      credentials: "same-origin",
    });
  } catch (error) {
    if (init.signal?.aborted || error instanceof DOMException && error.name === "AbortError") throw error;
    if (!readOnly) throw unknownOutcome();
    throw new ApiError(0, fa
      ? "ارتباط با برنامه برقرار نشد. اتصال شبکه را بررسی کنید و صفحه را تازه‌سازی کنید."
      : "Cannot connect to the application. Check your network connection and refresh the page.", "connection_unavailable");
  }

  if (!res.ok) {
    let msg = res.statusText || "Request failed";
    let code: string | undefined;
    try {
      const data = await res.json();
      code = typeof data.code === "string" ? data.code : undefined;
      msg = Array.isArray(data.detail)
        ? data.detail.map((item: { loc?: string[]; msg?: string }) => `${item.loc?.slice(1).join(".") || "Input"}: ${item.msg || "Invalid value"}`).join("; ")
        : data.detail || data.message || msg;
      if (document.documentElement.lang === "fa") {
        if (data.code === "insufficient_headroom") msg = "فضای خالی با احتساب حاشیه ایمنی کافی نیست. ابتدا فضا آزاد کنید؛ سپس سرویس‌ها را دستی راه‌اندازی کنید.";
        if (data.code === "operation_busy") msg = "یک عملیات دیگر در حال انجام است. پس از پایان آن دوباره تلاش کنید.";
        if (data.code === "operation_review_required") msg = "یک عملیات حساس نیمه‌تمام مانده است. مالک اصلی باید وضعیت آن را در گزارش عملیات بررسی کند.";
        if (data.code === "operation_coordination_unavailable") msg = "ثبت یا هماهنگی امن عملیات ناموفق بود. پیش از تلاش دوباره، وضعیت عملیات و فضای خالی و دسترسی دیسک سیستم را بررسی کنید.";
        if (data.code === "protected_data") msg = "برای حفظ اطلاعات محافظت‌شده، این تغییر متوقف شد. مسیر انتخابی و اتصال دیسک را بررسی کنید.";
        if (data.code === "storage_identity_changed") msg = "شناسه فضای ذخیره‌سازی با انتخاب قبلی مطابقت ندارد. اتصال هارد اصلی را بررسی کنید؛ نوشتن اطلاعات متوقف شد.";
        if (data.code === "storage_identity_review_required") msg = "قبل از شروع سرویس‌ها یا نوشتن داده، شناسهٔ دیسک‌های اصلی را در صفحهٔ ذخیره‌سازی بازبینی و تأیید کنید.";
        if (data.code === "transfer_samba_active") msg = "پیش از کپی، سرویس اشتراک فایل Samba را از صفحه سرویس‌ها متوقف کنید تا کاربران شبکه فایل‌ها را تغییر ندهند.";
        if (data.code === "transfer_application_active") msg = "برنامه‌ای به این فایل‌ها دسترسی دارد یا خروج آن مطمئن نبوده است. سرویس عکس و فایل را از صفحه سرویس‌ها به‌درستی متوقف کنید؛ دیتابیس برای بکاپ روشن بماند.";
        if (data.code === "backup_immich_running") msg = "سرور Immich را از صفحهٔ سرویس‌ها متوقف کنید. برای بکاپ کامل، دیتابیس PostgreSQL مربوط به Immich را روشن بگذارید.";
        if (data.code === "backup_immich_stop_unconfirmed") msg = "توقف سالم Immich تأیید نشد. پیش از تلاش دوباره، وضعیت و گزارش سرور Immich را در صفحهٔ سرویس‌ها بررسی کنید.";
        if (data.code === "encrypted_backup_not_confirmed") msg = "صحت بکاپ رمزنگاری‌شده تأیید نشد. رمز بکاپ، اتصال دیسک و فضای خالی را بررسی کنید.";
        if (data.code === "transfer_storage_unavailable") msg = "اتصال، شناسه یا فرمت فضای ذخیره‌سازی قابل تأیید نیست. دیسک را متصل کنید و برای مقصد، فضای لینوکسی سازگار انتخاب کنید.";
        if (data.code === "external_independent_disk_required") msg = "مقصد بکاپ باید روی هارد فیزیکی جدا از سیستم‌عامل و همه مبدأها باشد. پارتیشن دیگرِ همان هارد کافی نیست؛ جدابودن دیسک باید قابل تأیید باشد.";
        if (data.code === "immich_database_unavailable") msg = "برای بکاپ کامل، دیتابیس Immich باید روشن و به کتابخانهٔ فعلی متصل باشد. اتصال را بررسی کنید یا به‌صراحت گزینهٔ فقط فایل‌ها را انتخاب کنید.";
        if (data.code === "transfer_destination_exists") msg = "این پوشه مقصد از قبل وجود دارد. نام تازه‌ای انتخاب کنید؛ اطلاعات قبلی بازنویسی نمی‌شوند.";
        if (data.code === "transfer_insufficient_space") msg = "فضای مقصد با درنظرگرفتن حاشیه ایمنی کافی نیست. هیچ فایلی کپی نشد.";
        if (data.code === "transfer_review_required") msg = "کپی به بررسی نیاز دارد. جزئیات: " + msg;
        if (data.code === "administrative_service_unavailable") msg = "سرویس مدیریتی موقتاً در دسترس نیست؛ نتیجه عملیات تأیید نشده است. کمی صبر کنید و پیش از تکرار تغییرات، گزارش عملیات را بررسی کنید.";
      }
    } catch {
      /* ignore */
    }
    throw new ApiError(res.status, msg, code);
  }
  try {
    return (await res.json()) as T;
  } catch (error) {
    if (init.signal?.aborted || error instanceof DOMException && error.name === "AbortError") throw error;
    if (!readOnly) throw unknownOutcome();
    throw new ApiError(res.status, fa
      ? "پاسخ برنامه قابل خواندن نیست. صفحه را تازه‌سازی کنید؛ اگر خطا ادامه داشت، گزارش را بررسی کنید."
      : "The application response could not be read. Refresh the page; if the problem continues, check the logs.", "invalid_response");
  }
}
