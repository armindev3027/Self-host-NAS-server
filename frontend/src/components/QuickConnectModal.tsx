import { ArrowUpRight, Check, Copy, Download, FolderOpen, Globe, Laptop, QrCode, Smartphone } from "lucide-react";
import { useEffect, useMemo, useState } from "react";
import { apiFetch } from "../api/client";
import type { SambaShareItem } from "../api/types";
import { useI18n } from "../i18n";
import { copyTextToClipboard } from "../utils/clipboard";
import { generateQrMatrix } from "../utils/qr";
import { DialogModal } from "./DialogModal";

function QrSvg({ value, label, size = 118 }: { value: string; label: string; size?: number }) {
  const matrix = useMemo(() => generateQrMatrix(value), [value]);
  if (!matrix) return null;
  const n = matrix.length;
  const pad = 2;
  const view = n + pad * 2;
  return (
    <svg
      width={size}
      height={size}
      viewBox={`0 0 ${view} ${view}`}
      role="img"
      aria-label={`QR Code: ${label}`}
      style={{
        display: "block",
        background: "#ffffff",
        borderRadius: "12px",
        padding: "6px",
        border: "1px solid var(--border-hairline)",
        flexShrink: 0,
      }}
    >
      <rect width={view} height={view} fill="#ffffff" />
      {matrix.map((row, r) =>
        row.map((dark, c) =>
          dark ? <rect key={`${r}-${c}`} x={c + pad} y={r + pad} width={1} height={1} fill="#111317" /> : null,
        ),
      )}
    </svg>
  );
}

type ConnectTab = "mobile" | "windows" | "browser";

export function QuickConnectModal({
  open,
  onClose,
  hostIp,
  mdnsHost,
  immichUrl,
  webFilesUrl,
  shares,
}: {
  open: boolean;
  onClose: () => void;
  hostIp: string;
  mdnsHost?: string;
  immichUrl?: string;
  webFilesUrl?: string | null;
  shares?: { name: string; unc: string; description?: string }[];
}) {
  const { lang, t } = useI18n();
  const [tab, setTab] = useState<ConnectTab>("mobile");
  const [copiedKey, setCopiedKey] = useState("");
  const [loadedShares, setLoadedShares] = useState<{ name: string; unc: string }[]>([]);
  const [selectedShare, setSelectedShare] = useState("");
  const [driveLetter, setDriveLetter] = useState("*");

  useEffect(() => {
    if (!open) return;
    if (shares && shares.length > 0) {
      setLoadedShares(shares);
      setSelectedShare((prev) => (shares.some((s) => s.name === prev) ? prev : shares[0].name));
      return;
    }
    apiFetch<{ shares?: SambaShareItem[] }>("/api/shares/overview")
      .then((res) => {
        if (res.shares && res.shares.length > 0) {
          const list = res.shares.map((s) => ({ name: s.name, unc: s.unc }));
          setLoadedShares(list);
          setSelectedShare((prev) => (list.some((s) => s.name === prev) ? prev : list[0].name));
        }
      })
      .catch(() => undefined);
  }, [open, shares]);

  const hubIpUrl = `http://${hostIp}/`;
  const hubMdnsUrl = mdnsHost ? `http://${mdnsHost}/` : hubIpUrl;
  const immichWebUrl = immichUrl ? immichUrl.replace(/\/+$/, "") : `http://${hostIp}:2283`;
  const immichApiUrl = `${immichWebUrl}/api`;
  const filesUrl = webFilesUrl || `http://${hostIp}/files/`;

  const shareList =
    loadedShares.length > 0
      ? loadedShares
      : shares && shares.length > 0
        ? shares
        : [{ name: "CloudData", unc: `\\\\${hostIp}\\CloudData` }];
  const activeShare = shareList.find((s) => s.name === selectedShare) ?? shareList[0];
  const shareUnc = activeShare.unc;

  const doCopy = (key: string, val: string) => {
    copyTextToClipboard(val).then((ok) => {
      if (!ok) return;
      setCopiedKey(key);
      window.setTimeout(() => setCopiedKey(""), 1800);
    });
  };

  const downloadWinBat = () => {
    const driveTarget = driveLetter === "*" ? "*" : driveLetter.endsWith(":") ? driveLetter : `${driveLetter}:`;
    const isAuto = driveTarget === "*";
    const bat = [
      "@echo off",
      `echo Connecting to ${shareUnc}...`,
      isAuto ? "" : `net use ${driveTarget} /delete /y >nul 2>&1`,
      `net use ${driveTarget} "${shareUnc}" /persistent:yes`,
      `if %errorlevel%==0 (`,
      `  echo Connected! Opening Windows Explorer...`,
      `  explorer.exe "${shareUnc}"`,
      `) else (`,
      `  echo.`,
      `  echo Tip: Opening ${shareUnc} directly — enter your NAS username and password if Windows prompts.`,
      `  explorer.exe "${shareUnc}"`,
      `  pause`,
      `)`,
      "",
    ]
      .filter(Boolean)
      .join("\r\n");
    const blob = new Blob([bat], { type: "application/bat" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    const tag = driveLetter === "*" ? "Auto" : driveLetter[0];
    a.download = `Connect-${activeShare.name}-${tag}.bat`;
    a.click();
    URL.revokeObjectURL(url);
  };

  return (
    <DialogModal
      open={open}
      size="lg"
      icon={<QrCode size={18} />}
      title={t.common.quickConnect}
      subtitle={
        lang === "fa"
          ? "نوع دستگاه خود را انتخاب کنید تا لینک، QR کد یا فایل اتصال همان دستگاه نمایش داده شود"
          : "Pick a device tab below to get its dedicated link, QR code, or Windows mapper"
      }
      onClose={onClose}
      closeLabel={t.common.close}
      footer={
        <button type="button" className="btn" onClick={onClose}>
          {t.common.close}
        </button>
      }
    >
      <div style={{ display: "flex", flexDirection: "column", gap: "1rem" }}>
        <div role="tablist" aria-label={t.common.quickConnect} className="tablist">
          <button type="button" role="tab" aria-selected={tab === "mobile"} onClick={() => setTab("mobile")}>
            <span style={{ display: "inline-flex", alignItems: "center", gap: "0.4rem" }}>
              <Smartphone size={14} aria-hidden="true" />
              <span>{lang === "fa" ? "۱. اپلیکیشن موبایل (گالری)" : "1. Mobile Photo App"}</span>
            </span>
          </button>
          <button type="button" role="tab" aria-selected={tab === "windows"} onClick={() => setTab("windows")}>
            <span style={{ display: "inline-flex", alignItems: "center", gap: "0.4rem" }}>
              <Laptop size={14} aria-hidden="true" />
              <span>{lang === "fa" ? "۲. ویندوز و پوشه شبکه" : "2. Windows PC Drive"}</span>
            </span>
          </button>
          <button type="button" role="tab" aria-selected={tab === "browser"} onClick={() => setTab("browser")}>
            <span style={{ display: "inline-flex", alignItems: "center", gap: "0.4rem" }}>
              <Globe size={14} aria-hidden="true" />
              <span>{lang === "fa" ? "۳. باز کردن در مرورگر" : "3. Web Browser Links"}</span>
            </span>
          </button>
        </div>

        {/* TAB 1: MOBILE APP */}
        <div role="tabpanel" hidden={tab !== "mobile"}>
          <div style={{ display: "flex", flexDirection: "column", gap: "0.85rem" }}>
            <div className="step-guide-item">
              <span className="step-badge">1</span>
              <div style={{ fontSize: "0.84rem" }}>
                <strong>{lang === "fa" ? "اپلیکیشن Immich را روی گوشی نصب کنید" : "Install the Immich app on your phone"}</strong>
                <div className="field-hint">
                  {lang === "fa"
                    ? "برای اندروید (Google Play) یا آیفون (App Store) برنامه رایگان Immich را دریافت و باز کنید."
                    : "Available free on Google Play and Apple App Store."}
                </div>
              </div>
            </div>

            <div className="step-guide-item" style={{ flexWrap: "wrap", justifyContent: "space-between", alignItems: "center" }}>
              <div style={{ display: "flex", alignItems: "flex-start", gap: "0.65rem", flex: "1 1 260px", minWidth: 0 }}>
                <span className="step-badge">2</span>
                <div style={{ display: "flex", flexDirection: "column", gap: "0.45rem", minWidth: 0, width: "100%" }}>
                  <strong style={{ fontSize: "0.84rem" }}>
                    {lang === "fa" ? "آدرس زیر را در اپ وارد یا QR کد کنار را اسکن کنید:" : "Enter this Server Endpoint URL in the Immich app (or scan QR):"}
                  </strong>
                  <span className="field-hint">
                    {lang === "fa" ? "آدرس سرور مخصوص اپ موبایل Immich:" : "Immich Mobile Server Endpoint URL:"}
                  </span>
                  <div className="unc-chip">
                    <code className="unc-code">{immichApiUrl}</code>
                    <button type="button" className="btn btn-sm btn-primary" onClick={() => doCopy("im", immichApiUrl)}>
                      {copiedKey === "im" ? <Check size={13} /> : <Copy size={13} />}
                      <span>{copiedKey === "im" ? t.common.copied : t.common.copy}</span>
                    </button>
                  </div>
                </div>
              </div>
              <div style={{ display: "flex", flexDirection: "column", alignItems: "center", gap: "0.35rem" }}>
                <QrSvg value={immichApiUrl} label={immichApiUrl} />
                <span className="field-hint">{lang === "fa" ? "اسکن در اپ Immich" : "Scan in Immich"}</span>
              </div>
            </div>
          </div>
        </div>

        {/* TAB 2: WINDOWS PC DRIVE + QR */}
        <div role="tabpanel" hidden={tab !== "windows"}>
          <div style={{ display: "flex", flexDirection: "column", gap: "0.85rem" }}>
            <div className="step-guide-item">
              <span className="step-badge">1</span>
              <div style={{ display: "flex", flexDirection: "column", gap: "0.65rem", width: "100%" }}>
                <div>
                  <strong style={{ fontSize: "0.86rem" }}>
                    {lang === "fa" ? "ساخت درایو شبکه داخل This PC ویندوز (ساده و خودکار)" : "1-Click Windows Network Drive Mapper (.bat)"}
                  </strong>
                  <div className="field-hint">
                    {lang === "fa"
                      ? "پوشه اشتراکی را انتخاب و فایل اتصال را دانلود و اجرا کنید؛ ویندوز آن را مثل یک درایو ثابت در This PC نشان می‌دهد."
                      : "Pick a shared folder and download the .bat mapper to mount it inside Windows Explorer."}
                  </div>
                </div>

                <div className="card-grid" style={{ gridTemplateColumns: "1.4fr 1fr" }}>
                  <div className="field">
                    <label htmlFor="qc-share">{lang === "fa" ? "انتخاب پوشه سرور:" : "Shared Folder:"}</label>
                    <select
                      id="qc-share"
                      dir="ltr"
                      className="select mono"
                      value={activeShare.name}
                      onChange={(e) => setSelectedShare(e.target.value)}
                    >
                      {shareList.map((s) => (
                        <option key={s.name} value={s.name}>{s.name} ({s.unc})</option>
                      ))}
                    </select>
                  </div>
                  <div className="field">
                    <label htmlFor="qc-drv">
                      {lang === "fa" ? "نام درایو در This PC:" : "Windows Drive Letter:"}
                    </label>
                    <select id="qc-drv" dir="ltr" className="select mono" value={driveLetter} onChange={(e) => setDriveLetter(e.target.value)}>
                      <option value="*">{lang === "fa" ? "انتخاب خودکار (*)" : "Auto (*)"}</option>
                      {["Z:", "Y:", "X:", "N:", "M:"].map((d) => (
                        <option key={d} value={d}>{d}</option>
                      ))}
                    </select>
                  </div>
                </div>

                <div className="topbar-group">
                  <button type="button" className="btn btn-primary btn-sm" onClick={downloadWinBat}>
                    <Download size={14} aria-hidden="true" />
                    <span>
                      {lang === "fa" ? `دانلود اسکریپت اتصال ${activeShare.name} (.bat)` : `Download ${activeShare.name} Mapper (.bat)`}
                    </span>
                  </button>
                  <span className="field-hint">
                    {lang === "fa"
                      ? "در صفحه سیاه اجرا، نام کاربری و رمز پوشه شبکه خود را وارد کنید."
                      : "Enter your NAS SMB username and password if Windows prompts."}
                  </span>
                </div>
              </div>
            </div>

            <div className="step-guide-item" style={{ flexWrap: "wrap", justifyContent: "space-between", alignItems: "center" }}>
              <div style={{ display: "flex", alignItems: "flex-start", gap: "0.65rem", flex: "1 1 260px", minWidth: 0 }}>
                <span className="step-badge">2</span>
                <div style={{ display: "flex", flexDirection: "column", gap: "0.45rem", width: "100%", minWidth: 0 }}>
                  <strong style={{ fontSize: "0.84rem" }}>
                    {lang === "fa" ? "روش دوم (کپی مستقیم آدرس در File Explorer یا اسکن موبایل):" : "Alternative: Copy UNC Path or Scan to Open Files:"}
                  </strong>
                  <div className="unc-chip">
                    <code className="unc-code">{shareUnc}</code>
                    <button type="button" className="btn btn-sm" onClick={() => doCopy("unc", shareUnc)}>
                      {copiedKey === "unc" ? <Check size={13} /> : <Copy size={13} />}
                      <span>{copiedKey === "unc" ? t.common.copied : t.common.copy}</span>
                    </button>
                  </div>
                  <div className="unc-chip">
                    <code className="unc-code">{filesUrl}</code>
                    <button type="button" className="btn btn-sm" onClick={() => doCopy("fb2", filesUrl)}>
                      {copiedKey === "fb2" ? <Check size={13} /> : <Copy size={13} />}
                      <span>{copiedKey === "fb2" ? t.common.copied : t.common.copy}</span>
                    </button>
                  </div>
                </div>
              </div>
              <div style={{ display: "flex", flexDirection: "column", alignItems: "center", gap: "0.3rem" }}>
                <QrSvg value={filesUrl} label={filesUrl} size={104} />
                <span className="field-hint">{lang === "fa" ? "QR پوشه فایل‌ها" : "Files QR"}</span>
              </div>
            </div>
          </div>
        </div>

        {/* TAB 3: WEB BROWSER LINKS WITH QR FOR EVERY LINK */}
        <div role="tabpanel" hidden={tab !== "browser"}>
          <div style={{ display: "flex", flexDirection: "column", gap: "0.75rem" }}>
            <div className="drive-box" style={{ flexDirection: "row", flexWrap: "wrap", alignItems: "center", justifyContent: "space-between", gap: "0.85rem" }}>
              <div style={{ display: "flex", flexDirection: "column", gap: "0.45rem", flex: "1 1 280px", minWidth: 0 }}>
                <div className="card-header" style={{ flexWrap: "wrap" }}>
                  <div style={{ display: "flex", alignItems: "center", gap: "0.5rem" }}>
                    <FolderOpen size={16} style={{ color: "var(--accent)" }} aria-hidden="true" />
                    <strong>{lang === "fa" ? "مدیریت فایل‌های وب (FileBrowser)" : "Web File Manager (FileBrowser)"}</strong>
                  </div>
                  <a href={filesUrl} target="_blank" rel="noreferrer" className="btn btn-sm btn-primary">
                    {t.common.open} <ArrowUpRight size={13} aria-hidden="true" />
                  </a>
                </div>
                <span className="field-hint">
                  {lang === "fa" ? "آپلود، دانلود و مرور پوشه‌ها از داخل مرورگر گوشی یا کامپیوتر." : "Browse, upload, and download folders directly from any browser."}
                </span>
                <div className="unc-chip">
                  <code className="unc-code">{filesUrl}</code>
                  <button type="button" className="btn btn-sm" onClick={() => doCopy("fb", filesUrl)}>
                    {copiedKey === "fb" ? <Check size={13} /> : <Copy size={13} />}
                    <span>{copiedKey === "fb" ? t.common.copied : t.common.copy}</span>
                  </button>
                </div>
              </div>
              <QrSvg value={filesUrl} label={filesUrl} size={96} />
            </div>

            <div className="drive-box" style={{ flexDirection: "row", flexWrap: "wrap", alignItems: "center", justifyContent: "space-between", gap: "0.85rem" }}>
              <div style={{ display: "flex", flexDirection: "column", gap: "0.45rem", flex: "1 1 280px", minWidth: 0 }}>
                <div className="card-header" style={{ flexWrap: "wrap" }}>
                  <div style={{ display: "flex", alignItems: "center", gap: "0.5rem" }}>
                    <Smartphone size={16} style={{ color: "var(--accent)" }} aria-hidden="true" />
                    <strong>{lang === "fa" ? "گالری عکس تحت وب (Immich)" : "Immich Web Photo Gallery"}</strong>
                  </div>
                  <a href={immichWebUrl} target="_blank" rel="noreferrer" className="btn btn-sm">
                    {t.common.open} <ArrowUpRight size={13} aria-hidden="true" />
                  </a>
                </div>
                <span className="field-hint">
                  {lang === "fa" ? "مشاهده تمام عکس‌ها، ویدئوها و آلبوم‌ها در مرورگر." : "View photos, videos, and shared albums in a browser."}
                </span>
                <div className="unc-chip">
                  <code className="unc-code">{immichWebUrl}</code>
                  <button type="button" className="btn btn-sm" onClick={() => doCopy("imweb", immichWebUrl)}>
                    {copiedKey === "imweb" ? <Check size={13} /> : <Copy size={13} />}
                    <span>{copiedKey === "imweb" ? t.common.copied : t.common.copy}</span>
                  </button>
                </div>
              </div>
              <QrSvg value={immichWebUrl} label={immichWebUrl} size={96} />
            </div>

            <div className="drive-box" style={{ flexDirection: "row", flexWrap: "wrap", alignItems: "center", justifyContent: "space-between", gap: "0.85rem" }}>
              <div style={{ display: "flex", flexDirection: "column", gap: "0.45rem", flex: "1 1 280px", minWidth: 0 }}>
                <div style={{ display: "flex", alignItems: "center", gap: "0.5rem" }}>
                  <Globe size={16} style={{ color: "var(--accent)" }} aria-hidden="true" />
                  <strong>{lang === "fa" ? "پنل مدیریت سرور (آدرس ثابت .local و IP)" : "NAS Control Panel (.local & IP)"}</strong>
                </div>
                <span className="field-hint">
                  {lang === "fa" ? "آدرس .local حتی با تغییر IP مودم همچنان متصل می‌ماند." : "The .local address stays valid even if router DHCP changes your IP."}
                </span>
                <div className="unc-chip">
                  <code className="unc-code">{hubMdnsUrl}</code>
                  <button type="button" className="btn btn-sm" onClick={() => doCopy("mdns", hubMdnsUrl)}>
                    {copiedKey === "mdns" ? <Check size={13} /> : <Copy size={13} />}
                    <span>{copiedKey === "mdns" ? t.common.copied : t.common.copy}</span>
                  </button>
                </div>
                <div className="unc-chip">
                  <code className="unc-code">{hubIpUrl}</code>
                  <button type="button" className="btn btn-sm" onClick={() => doCopy("ip", hubIpUrl)}>
                    {copiedKey === "ip" ? <Check size={13} /> : <Copy size={13} />}
                    <span>{copiedKey === "ip" ? t.common.copied : t.common.copy}</span>
                  </button>
                </div>
              </div>
              <QrSvg value={hubMdnsUrl} label={hubMdnsUrl} size={96} />
            </div>
          </div>
        </div>
      </div>
    </DialogModal>
  );
}
