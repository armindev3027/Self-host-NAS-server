import { ArrowUpRight, Search } from "lucide-react";
import { useId, useLayoutEffect, useState } from "react";
import type { PageKey } from "../api/types";
import { useI18n } from "../i18n";
import { DialogModal } from "./DialogModal";

export interface PaletteItem {
  id: string;
  label: string;
  page?: PageKey;
  href?: string;
}

export function CommandPalette({
  open,
  onClose,
  items,
  onSelectPage,
}: {
  open: boolean;
  onClose: () => void;
  items: PaletteItem[];
  onSelectPage: (page: PageKey) => void;
}) {
  const { lang, t } = useI18n();
  const searchId = useId();
  const [query, setQuery] = useState("");
  const normalize = (value: string) => value.trim().toLowerCase().replace(/ي/g, "ی").replace(/ك/g, "ک").replace(/\u200c/g, "");
  const search = normalize(query);
  const filtered = items.filter((item) => normalize(item.label).includes(search));

  useLayoutEffect(() => {
    if (!open) setQuery("");
  }, [open]);

  return (
    <DialogModal
      open={open}
      size="md"
      icon={<Search size={18} />}
      title={t.common.quickJump}
      dismissOnBackdrop
      onClose={onClose}
      closeLabel={t.common.close}
    >
      <div className="quick-jump">
        <div className="field">
          <label htmlFor={searchId} className="visually-hidden">{lang === "fa" ? "جست‌وجوی صفحه یا برنامه" : "Find a page or app"}</label>
          <div className="quick-jump-search">
            <Search size={17} aria-hidden="true" />
            <input
              id={searchId}
              type="search"
              className="input"
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              onKeyDown={(event) => {
                if (event.key === "Escape" && !event.nativeEvent.isComposing) {
                  event.preventDefault();
                  onClose();
                }
              }}
              placeholder={lang === "fa" ? "نام صفحه یا برنامه…" : "Page or app name…"}
              data-dialog-focus=""
            />
          </div>
        </div>
        {filtered.length === 0 ? (
          <p className="quick-jump-empty" role="status">{lang === "fa" ? "صفحه یا برنامه‌ای پیدا نشد." : "No matching pages or apps."}</p>
        ) : (
          <ul className="nav-list" aria-label={lang === "fa" ? "نتایج جست‌وجو" : "Search results"}>
            {filtered.map((item) =>
              <li key={item.id}>
                {item.href ? (
                <a
                  href={item.href}
                  target="_blank"
                  rel="noreferrer"
                  className="nav-btn"
                  onClick={onClose}
                >
                  <span>{item.label}</span>
                  <ArrowUpRight size={16} aria-hidden="true" />
                </a>
              ) : (
                <button
                  type="button"
                  className="nav-btn"
                  onClick={() => {
                    if (item.page) onSelectPage(item.page);
                    onClose();
                  }}
                >
                  <span>{item.label}</span>
                </button>
                )}
            </li>,
          )}
          </ul>
        )}
      </div>
    </DialogModal>
  );
}
