import { Search } from "lucide-react";
import { useState } from "react";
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
  const { t } = useI18n();
  const [query, setQuery] = useState("");
  const filtered = items.filter((it) => it.label.toLowerCase().includes(query.trim().toLowerCase()));

  return (
    <DialogModal
      open={open}
      size="md"
      icon={<Search size={18} />}
      title={t.common.quickJump}
      onClose={onClose}
      closeLabel={t.common.close}
      footer={
        <button type="button" className="btn" onClick={onClose}>
          {t.common.close}
        </button>
      }
    >
      <div style={{ display: "flex", flexDirection: "column", gap: "0.75rem" }}>
        <div className="field">
          <label htmlFor="cmd-search" className="visually-hidden">{t.common.quickJump}</label>
          <div style={{ position: "relative", display: "flex", alignItems: "center" }}>
            <Search size={15} aria-hidden="true" style={{ position: "absolute", insetInlineStart: "0.75rem", color: "var(--text-muted)" }} />
            <input
              id="cmd-search"
              className="input"
              style={{ inlineSize: "100%", paddingInlineStart: "2.2rem" }}
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              placeholder={`${t.common.quickJump}…`}
              autoFocus
            />
          </div>
        </div>
        <div style={{ display: "flex", flexDirection: "column", gap: "0.25rem" }}>
          {filtered.map((item) =>
            item.href ? (
              <a
                key={item.id}
                href={item.href}
                target="_blank"
                rel="noreferrer"
                className="nav-btn"
                onClick={onClose}
              >
                <span>{item.label}</span>
              </a>
            ) : (
              <button
                key={item.id}
                type="button"
                className="nav-btn"
                onClick={() => {
                  if (item.page) onSelectPage(item.page);
                  onClose();
                }}
              >
                <span>{item.label}</span>
              </button>
            ),
          )}
        </div>
      </div>
    </DialogModal>
  );
}
