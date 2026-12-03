import { useEffect, useRef, useState } from "react";
import { ApiError, apiFetch } from "../api/client";
import { useI18n } from "../i18n";
import { ConfirmModal } from "./ConfirmModal";
import { ManagementNotice } from "./ManagementLayout";
import { RELEASES_URL, UPGRADE_GUIDE } from "../utils/projectLinks";

const endpoint = "/api/services/hub-upgrade";

interface Plan {
  installed_version: string | null;
  candidate: { version: string; min_version: string; manifest_sha256: string } | null;
  blockers: string[];
}

interface Job {
  id: string;
  installed_version: string;
  target_version: string;
  status: "running" | "succeeded" | "failed" | "interrupted" | "cancelled";
  phase: "checking" | "downloading" | "installing" | "done";
  error?: string | null;
  cancel_requested?: boolean;
}

interface UpgradeStatus {
  installed_version: string | null;
  job: Job | null;
}

const messages: Record<string, [string, string]> = {
  manual_install_required: ["برای فعال‌شدن ارتقا، یک بار نسخهٔ پشتیبانی‌شده را از خط فرمان نصب کنید.", "Install a supported release once from the command line to enable dashboard upgrades."],
  trust_key_required: ["کلید عمومی امضای انتشار باید روی میزبان تنظیم شود. راهنمای نصب را ببینید.", "Configure the release signing public key on the host. See the installation guide."],
  no_release: ["هنوز نسخهٔ پایداری برای ارتقا منتشر نشده است.", "No stable upgrade release has been published."],
  unsigned_release: ["نسخهٔ منتشرشده بستهٔ امضاشدهٔ کامل ندارد.", "The published release does not provide a complete signed update bundle."],
  up_to_date: ["نسخهٔ جدیدتری در دسترس نیست.", "No newer release is available."],
  intermediate_required: ["ابتدا باید به نسخهٔ میانی پشتیبانی‌شده ارتقا دهید.", "Install the supported intermediate release first."],
  review_required: ["ابتدا عملیات نیمه‌تمام را در تاریخچهٔ عملیات بررسی کنید.", "Review the interrupted operation in the operation history first."],
  operation_busy: ["عملیات دیگری در جریان است. بعد از پایان آن دوباره بررسی کنید.", "Another operation is in progress. Check again when it finishes."],
  upgrade_running: ["ارتقای دیگری در جریان است.", "An upgrade is already in progress."],
  package_sources_unavailable: ["مخازن نرم‌افزاری تأیید نشدند. بخش آمادگی سرور را باز کنید.", "Package repositories could not be verified. Open Host readiness."],
  host_not_ready: ["سرور آمادهٔ ارتقا نیست. بخش آمادگی سرور را باز کنید.", "The server is not ready to upgrade. Open Host readiness."],
  custom_config: ["این نصب مسیر تنظیمات اختصاصی دارد. ارتقا را از خط فرمان انجام دهید.", "This installation uses a custom configuration path. Upgrade from the command line."],
  version_changed: ["نسخهٔ نصب‌شده تغییر کرده است. دوباره نسخه‌ها را بررسی کنید.", "The installed version changed. Check for updates again."],
  release_changed: ["بسته پس از پیش‌نمایش تغییر کرده است. نسخه را دوباره بررسی و تأیید کنید.", "The update changed after preview. Check and confirm the release again."],
  release_unavailable: ["دریافت نسخه از GitHub ناموفق بود. اتصال میزبان را بررسی کنید.", "Could not retrieve the release from GitHub. Check the host connection."],
  invalid_signature: ["امضای نسخه با کلید مورد اعتماد مطابقت ندارد.", "The release signature did not match the trusted public key."],
  signature_tool_missing: ["ابزار OpenSSL روی میزبان در دسترس نیست.", "The OpenSSL verification tool is unavailable on the host."],
  invalid_checksum: ["صحت بستهٔ دریافت‌شده تأیید نشد.", "The downloaded bundle failed its checksum verification."],
  install_failed: ["نصب متوقف شد. نسخهٔ قبلی نصب است.", "Installation stopped. The previous version is still installed."],
  rolled_back: ["نصب ناموفق بود. نسخهٔ قبلی برگشت و سلامت داشبورد تأیید شد.", "Installation failed. The previous release was restored and the dashboard health check passed."],
  recovery_unconfirmed: ["بازگشت تأیید نشد. پیش از تلاش دوباره، گزارش عملیات و بازیابی نصب را بررسی کنید.", "Recovery could not be confirmed. Review the operation history and installer recovery before trying again."],
  interrupted: ["ارتقا قطع شد. گزارش عملیات را بررسی کنید.", "The upgrade was interrupted. Review the operation history."],
  launch_unconfirmed: ["شروع ارتقا تأیید نشد. پیش از ارسال دوباره، وضعیت را بررسی کنید.", "Upgrade launch was not confirmed. Check the status before submitting again."],
  status_unavailable: ["خواندن وضعیت ارتقا ناموفق بود.", "Upgrade status is unavailable."],
  cancel_too_late: ["مرحلهٔ قابل لغو تمام شده است. وضعیت ارتقا را بررسی کنید.", "This upgrade has passed the cancellation stage. Check its status."],
  no_matching_upgrade: ["وضعیت این درخواست تغییر کرده است. نتیجهٔ ارتقا را بررسی کنید.", "This request has changed. Check the upgrade status."],
};

export function HubUpgrade({ knownVersion }: { knownVersion?: string | null }) {
  const { lang } = useI18n();
  const fa = lang === "fa";
  const localize = (code: string) => messages[code]?.[fa ? 0 : 1]
    ?? (fa ? "بررسی یا اعتبارسنجی ارتقا ناموفق بود." : "The update check or verification failed.");
  const [state, setState] = useState<UpgradeStatus | null>(null);
  const [plan, setPlan] = useState<Plan | null>(null);
  const [busy, setBusy] = useState(false);
  const [checkedAt, setCheckedAt] = useState<Date | null>(null);
  const [confirm, setConfirm] = useState(false);
  const [error, setError] = useState("");
  const [disconnected, setDisconnected] = useState(false);
  const [cancelling, setCancelling] = useState(false);
  const pending = useRef<{ job: Job; deadline: number } | null>(null);

  useEffect(() => {
    let disposed = false;
    let timer: number;
    const controller = new AbortController();
    const refresh = async () => {
      try {
        const result = await apiFetch<UpgradeStatus>(endpoint, {
          signal: AbortSignal.any([controller.signal, AbortSignal.timeout(10000)]),
        });
        if (disposed) return;
        setDisconnected(false);
        const launched = pending.current;
        if (launched && result.job?.id !== launched.job.id && Date.now() < launched.deadline) return;
        if (launched && result.job?.id !== launched.job.id) {
          setError(fa ? "شروع ارتقا در وضعیت میزبان تأیید نشد." : "The host did not confirm upgrade launch.");
        }
        pending.current = null;
        setState(result);
      } catch {
        if (!disposed) setDisconnected(true);
      } finally {
        if (!disposed) timer = window.setTimeout(refresh, 4000);
      }
    };
    void refresh();
    return () => {
      disposed = true;
      controller.abort();
      window.clearTimeout(timer);
    };
  }, [fa]);

  const inspect = async () => {
    setBusy(true);
    setPlan(null);
    setError("");
    try {
      setPlan(await apiFetch<Plan>(endpoint + "/plan", { signal: AbortSignal.timeout(95000) }));
      setCheckedAt(new Date());
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : String(failure));
    } finally {
      setBusy(false);
    }
  };

  const start = async () => {
    if (!plan?.candidate) return;
    setBusy(true);
    setError("");
    try {
      const job = await apiFetch<Job>(endpoint, {
        method: "POST",
        signal: AbortSignal.timeout(40000),
        body: JSON.stringify({
          version: plan.candidate.version,
          manifest_sha256: plan.candidate.manifest_sha256,
          confirmed: true,
        }),
      });
      pending.current = { job, deadline: Date.now() + 20000 };
      setState({ installed_version: job.installed_version, job });
    } catch (failure) {
      setError(failure instanceof DOMException && failure.name === "TimeoutError" ? localize("launch_unconfirmed")
        : failure instanceof ApiError && messages[failure.message] ? localize(failure.message)
        : failure instanceof Error ? failure.message : String(failure));
    } finally {
      setConfirm(false);
      setPlan(null);
      setBusy(false);
    }
  };

  const job = state?.job;
  const running = job?.status === "running";
  const canCancel = running && (job.phase === "checking" || job.phase === "downloading");
  const cancel = async () => {
    if (!job || !canCancel) return;
    setCancelling(true);
    setError("");
    try {
      const result = await apiFetch<Job>(`${endpoint}/${encodeURIComponent(job.id)}/cancel`, {
        method: "POST",
        signal: AbortSignal.timeout(15000),
      });
      setState(current => current?.job?.id === result.id && current.job.status === "running"
        ? { ...current, job: result } : current);
    } catch (failure) {
      setError(failure instanceof DOMException && failure.name === "TimeoutError"
        ? (fa ? "پاسخ لغو دریافت نشد. وضعیت ارتقا را بررسی کنید." : "The cancel response timed out. Check the upgrade status.")
        : failure instanceof ApiError && messages[failure.message] ? localize(failure.message)
        : failure instanceof Error ? failure.message : String(failure));
    } finally {
      setCancelling(false);
    }
  };
  const version = state?.installed_version ?? plan?.installed_version;
  const phases = {
    checking: fa ? "در حال بررسی میزبان و امضا" : "Checking the host and signature",
    downloading: fa ? "در حال دریافت و اعتبارسنجی بسته" : "Downloading and verifying the bundle",
    installing: fa ? "در حال نصب و بررسی سلامت سرویس" : "Installing and checking service health",
    done: fa ? "پایان ارتقا" : "Upgrade finished",
  };

  return <section className="card">
    <div className="card-header">
      <h2 className="card-title">{fa ? "به‌روزرسانی" : "Software updates"}</h2>
      <button type="button" className="btn btn-primary" disabled={busy || running} onClick={() => void inspect()}>
        {busy && !confirm ? (fa ? "در حال بررسی…" : "Checking…")
          : (fa ? "بررسی نسخهٔ جدید" : "Check for update")}
      </button>
    </div>
    {version && !knownVersion && <p>{fa ? "نسخهٔ نصب‌شده" : "Installed version"}{" "}<span className="mono ltr">{version}</span></p>}
    {checkedAt && <p className="field-hint">
      {fa ? "آخرین بررسی" : "Last checked"}{" · "}<time dateTime={checkedAt.toISOString()}>
        {checkedAt.toLocaleString(fa ? "fa-IR" : "en")}
      </time>
    </p>}
    {job && <p role="status">
      <span className="mono ltr">{job.installed_version} → {job.target_version}</span>{" · "}
      {running ? (job.cancel_requested
        ? (fa ? "درخواست لغو ثبت شد. منتظر توقف آماده‌سازی هستیم." : "Cancellation requested. Waiting for preparation to stop.")
        : phases[job.phase]) : job.status === "succeeded"
        ? (fa ? "نسخهٔ جدید نصب شد و بررسی سلامت گذشت." : "The new release is installed and healthy.")
        : job.status === "cancelled" ? (fa ? "ارتقا پیش از نصب لغو شد." : "Upgrade cancelled before installation.")
          : localize(job.error ?? "interrupted")}
    </p>}
    {canCancel && <button type="button" className="btn btn-sm" disabled={cancelling || job.cancel_requested} onClick={() => void cancel()}>
      {fa ? "لغو ارتقا" : "Cancel upgrade"}
    </button>}
    {running && job.phase === "installing" && <p className="field-hint">
      {fa ? "پس از شروع نصب، سرور باید نصب یا بازگشت را کامل کند. می‌توانید این صفحه را ببندید."
        : "The server will finish installation or rollback. You can close this page."}
    </p>}
    {disconnected && <p className="field-hint">{running
      ? (fa ? "داشبورد موقتاً در دسترس نیست. وضعیت دوباره بررسی می‌شود." : "The dashboard is temporarily unavailable. Checking again automatically.")
      : localize("status_unavailable")}</p>}
    {error && <ManagementNotice title={fa ? "عملیات ارتقا نیاز به بررسی دارد" : "Update needs attention"} detail={error} />}
    {plan?.candidate && <p>
      {fa ? "نسخهٔ امضاشده" : "Signed release"}{" "}<span className="mono ltr">{plan.candidate.version}</span>
      {" · "}{fa ? "حداقل نسخهٔ مبدأ" : "Minimum installed version"}{" "}<span className="mono ltr">{plan.candidate.min_version}</span>
    </p>}
    {plan?.blockers.map(code => <ManagementNotice key={code}
      tone={code === "up_to_date" || code === "no_release" ? "info" : "warn"}
      title={localize(code)}
      action={(code === "trust_key_required" || code === "manual_install_required")
        ? <a className="btn" href={UPGRADE_GUIDE} target="_blank" rel="noopener noreferrer">{fa ? "راهنمای ارتقا" : "Upgrade guide"}</a>
        : undefined} />)}
    {plan?.candidate && <a className="quiet-link" href={RELEASES_URL + "/tag/v" + encodeURIComponent(plan.candidate.version)}
      target="_blank" rel="noopener noreferrer">{fa ? "یادداشت‌های این نسخه" : "Release notes for this version"}</a>}
    {plan?.candidate && !plan.blockers.length && <button type="button" className="btn btn-primary"
      disabled={busy || running || disconnected} onClick={() => setConfirm(true)}>
      {fa ? "بازبینی و تأیید ارتقا" : "Review and confirm upgrade"}
    </button>}
    <ConfirmModal open={confirm && !!plan?.candidate} title={fa ? "تأیید ارتقای برنامهٔ NAS" : "Confirm NAS Hub upgrade"}
      message={fa ? `نسخهٔ ${plan?.candidate?.version ?? ""} نصب می‌شود.` : `Version ${plan?.candidate?.version ?? ""} will be installed.`}
      bullets={fa ? ["داشبورد ممکن است هنگام راه‌اندازی نسخهٔ جدید موقتاً قطع شود.",
        "پیش از ارتقا، از داده‌ها و تنظیمات بکاپ قابل بازیابی داشته باشید. بازگشت برنامه، بسته‌های سیستم‌عامل را برنمی‌گرداند."]
        : ["The dashboard may disconnect briefly while the new release starts.",
          "Have a recoverable backup of data and settings. Application rollback does not roll back OS packages."]}
      confirmLabel={fa ? "شروع ارتقا" : "Start upgrade"} busy={busy}
      onConfirm={() => void start()} onCancel={() => { if (!busy) setConfirm(false); }} />
  </section>;
}
