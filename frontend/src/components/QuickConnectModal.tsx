import { ArrowUpRight, Check, Copy, Download, Globe, Laptop, QrCode, Smartphone } from "lucide-react";
import { useEffect, useId, useMemo, useRef, useState, type KeyboardEvent } from "react";
import { useI18n } from "../i18n";
import { copyTextToClipboard } from "../utils/clipboard";
import { generateQrMatrix } from "../utils/qr";
import { DialogModal } from "./DialogModal";

const TABS = [
  { key: "mobile", icon: Smartphone, en: "Phone", fa: "گوشی" },
  { key: "windows", icon: Laptop, en: "Windows", fa: "ویندوز" },
  { key: "browser", icon: Globe, en: "Browser", fa: "مرورگر" },
] as const;

function QrSvg({ value, label }: { value: string; label: string }) {
  const matrix = useMemo(() => generateQrMatrix(value), [value]);
  if (!matrix) return null;
  const pad = 4;
  const view = matrix.length + pad * 2;
  return (
    <svg className="connect-qr" viewBox={`0 0 ${view} ${view}`} role="img" aria-label={label} shapeRendering="crispEdges">
      <rect width={view} height={view} fill="#ffffff" />
      {matrix.map((row, y) => row.map((dark, x) =>
        dark ? <rect key={`${x}-${y}`} x={x + pad} y={y + pad} width={1} height={1} fill="#111317" /> : null,
      ))}
    </svg>
  );
}

export function QuickConnectModal({
  open,
  onClose,
  hostIp,
  mdnsHost,
  immichUrl,
  webFilesUrl,
  shares = [],
}: {
  open: boolean;
  onClose: () => void;
  hostIp: string;
  mdnsHost?: string;
  immichUrl?: string | null;
  webFilesUrl?: string | null;
  shares?: { name: string; unc: string }[];
}) {
  const { lang, t } = useI18n();
  const fa = lang === "fa";
  const id = useId();
  const [activeTab, setActiveTab] = useState(0);
  const [selectedShare, setSelectedShare] = useState("");
  const [driveLetter, setDriveLetter] = useState("*");
  const [copied, setCopied] = useState("");
  const [copyError, setCopyError] = useState("");
  const copyTimer = useRef<number | undefined>(undefined);
  const currentShare = shares.find((share) => share.name === selectedShare) ?? shares[0];
  const dashboardUrl = new URL("/", window.location.origin).href;
  const lanHost = mdnsHost || hostIp;
  const lanUrl = lanHost && window.location.protocol === "http:" ? `http://${lanHost}/` : null;

  useEffect(() => () => window.clearTimeout(copyTimer.current), []);

  const copy = async (value: string) => {
    window.clearTimeout(copyTimer.current);
    setCopied("");
    setCopyError("");
    if (await copyTextToClipboard(value)) {
      setCopied(value);
      copyTimer.current = window.setTimeout(() => setCopied(""), 1800);
    } else {
      setCopyError(fa ? "کپی خودکار ناموفق بود. آدرس را انتخاب و دستی کپی کنید." : "Automatic copy failed. Select and copy the address manually.");
    }
  };

  const handleTabKey = (event: KeyboardEvent<HTMLDivElement>) => {
    const direction = fa ? -1 : 1;
    let next;
    switch (event.key) {
      case "ArrowRight": next = (activeTab + direction + TABS.length) % TABS.length; break;
      case "ArrowLeft": next = (activeTab - direction + TABS.length) % TABS.length; break;
      case "Home": next = 0; break;
      case "End": next = TABS.length - 1; break;
      default: return;
    }
    event.preventDefault();
    setActiveTab(next);
    event.currentTarget.querySelectorAll<HTMLButtonElement>('[role="tab"]')[next]?.focus();
  };

  const mapperAvailable = Boolean(currentShare && /^\\\\[A-Za-z0-9._-]+\\[A-Za-z0-9 _.\x24-]+$/.test(currentShare.unc));
  const downloadMapper = () => {
    if (!currentShare || !mapperAvailable) return;
    const bat = [
      "@echo off",
      `net use ${driveLetter} "${currentShare.unc}" /persistent:yes`,
      "if errorlevel 1 (",
      "  echo Connection failed. Check your credentials or choose another drive letter.",
      "  pause",
      "  exit /b 1",
      ")",
      `explorer.exe "${currentShare.unc}"`,
      "",
    ].join("\r\n");
    const url = URL.createObjectURL(new Blob([bat], { type: "application/bat" }));
    const link = document.createElement("a");
    link.href = url;
    link.download = `Connect-${currentShare.name}.bat`;
    link.click();
    window.setTimeout(() => URL.revokeObjectURL(url), 1000);
  };

  const address = (value: string) => (
    <div className="connect-address">
      <code className="mono ltr">{value}</code>
      <button type="button" className="btn btn-sm" onClick={() => void copy(value)} aria-label={`${t.common.copy} ${value}`}>
        {copied === value ? <Check size={15} aria-hidden="true" /> : <Copy size={15} aria-hidden="true" />}
        {copied === value ? t.common.copied : t.common.copy}
      </button>
    </div>
  );

  const linkCard = (title: string, value: string, showOpen = true, extraAddress?: string | null) => (
    <div className="connect-card">
      <div className="connect-card-content">
        <div className="connect-card-head">
          <h3>{title}</h3>
          {showOpen && (
            <a href={value} target="_blank" rel="noreferrer" className="btn btn-sm" aria-label={`${t.common.open} ${title}`}>
              {t.common.open}<ArrowUpRight size={14} aria-hidden="true" />
            </a>
          )}
        </div>
        {address(value)}
        {extraAddress && extraAddress !== value && address(extraAddress)}
      </div>
      <QrSvg value={extraAddress || value} label={`QR · ${title}`} />
    </div>
  );

  const panel = (index: number) => ({
    id: `${id}-panel-${index}`,
    role: "tabpanel",
    "aria-labelledby": `${id}-tab-${index}`,
    hidden: activeTab !== index,
    tabIndex: 0,
  });

  return (
    <DialogModal
      open={open}
      size="lg"
      icon={<QrCode size={18} />}
      title={t.common.quickConnect}
      subtitle={fa ? "برای دیدن روش اتصال، دستگاه خود را انتخاب کنید." : "Choose how you want to connect to the NAS."}
      dismissOnBackdrop
      onClose={onClose}
      closeLabel={t.common.close}
      error={copyError}
    >
      <div className="connect-layout">
        <div role="tablist" aria-label={fa ? "روش اتصال" : "Connection method"} className="tablist connect-tabs" onKeyDown={handleTabKey}>
          {TABS.map(({ key, icon: Icon, en, fa: labelFa }, index) => (
            <button
              key={key}
              id={`${id}-tab-${index}`}
              type="button"
              role="tab"
              aria-selected={activeTab === index}
              aria-controls={`${id}-panel-${index}`}
              tabIndex={activeTab === index ? 0 : -1}
              data-dialog-focus={activeTab === index ? "" : undefined}
              onClick={() => setActiveTab(index)}
            >
              <Icon size={16} aria-hidden="true" /> {fa ? labelFa : en}
            </button>
          ))}
        </div>

        <div {...panel(0)}>
          <div className="connect-stack">
            {immichUrl ? (
              <>
                <p className="connect-hint">{fa ? "اپ Immich را باز کنید و آدرس سرور را در صفحهٔ ورود وارد کنید." : "Open the Immich app and enter the server address on its sign-in screen."}</p>
                {linkCard(fa ? "آدرس سرور Immich" : "Immich server address", immichUrl, false)}
              </>
            ) : (
              <p className="overview-empty">{fa ? "آدرس گالری Immich در این نصب تنظیم نشده است." : "No Immich address is configured on this NAS."}</p>
            )}
          </div>
        </div>

        <div {...panel(1)}>
          {currentShare ? (
            <div className="connect-stack">
              <div className="card-grid">
                <div className="field">
                  <label htmlFor={`${id}-share`}>{fa ? "پوشهٔ اشتراکی" : "Shared folder"}</label>
                  <select id={`${id}-share`} className="select" value={currentShare.name} onChange={(event) => setSelectedShare(event.target.value)}>
                    {shares.map((share) => <option key={share.name} value={share.name}>{share.name}</option>)}
                  </select>
                </div>
                {mapperAvailable && (
                  <div className="field">
                    <label htmlFor={`${id}-drive`}>{fa ? "حرف درایو" : "Drive letter"}</label>
                    <select id={`${id}-drive`} className="select" value={driveLetter} onChange={(event) => setDriveLetter(event.target.value)}>
                      <option value="*">{fa ? "خودکار" : "Automatic"}</option>
                      {["Z:", "Y:", "X:", "N:", "M:"].map((letter) => <option key={letter}>{letter}</option>)}
                    </select>
                  </div>
                )}
              </div>
              <p className="connect-hint">{fa ? "این آدرس را در نوار آدرس File Explorer وارد کنید. اگر ویندوز درخواست کرد، نام کاربری و رمز اشتراک شبکه را وارد کنید." : "Paste this address into File Explorer. Enter your NAS file-sharing credentials if Windows asks."}</p>
              {address(currentShare.unc)}
              {mapperAvailable && (
                <div>
                  <button type="button" className="btn btn-sm btn-primary" onClick={downloadMapper}>
                    <Download size={15} aria-hidden="true" />{fa ? "دانلود فایل اتصال ویندوز (.bat)" : "Download Windows mapper (.bat)"}
                  </button>
                </div>
              )}
            </div>
          ) : (
            <p className="overview-empty">{fa ? "در حال حاضر پوشه‌ای برای اتصال ویندوز در دسترس نیست." : "No Windows shares are currently available."}</p>
          )}
        </div>

        <div {...panel(2)}>
          <div className="connect-stack">
            {linkCard(fa ? "داشبورد NAS" : "NAS dashboard", dashboardUrl, false, lanUrl)}
            {webFilesUrl && linkCard(fa ? "مدیریت فایل‌ها در وب" : "Web file manager", webFilesUrl)}
            {immichUrl && linkCard(fa ? "گالری عکس Immich" : "Immich photo gallery", immichUrl)}
          </div>
        </div>
        <span className="visually-hidden" role="status">{copied && t.common.copied}</span>
      </div>
    </DialogModal>
  );
}
