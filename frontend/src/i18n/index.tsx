import React, { createContext, useContext, useEffect, useState } from "react";
import type { Lang } from "../api/types";
import { en, type Messages } from "./en";
import { fa } from "./fa";

interface I18nCtx {
  lang: Lang;
  setLang: (lang: Lang) => void;
  t: Messages;
}

const Ctx = createContext<I18nCtx>({
  lang: "en",
  setLang: () => undefined,
  t: en,
});

export function I18nProvider({
  initialLang = "en",
  children,
}: {
  initialLang?: Lang;
  children: React.ReactNode;
}) {
  const [lang, setLangState] = useState<Lang>(() => {
    try {
      const saved = localStorage.getItem("shnas_lang");
      if (saved === "en" || saved === "fa") return saved;
    } catch {
      /* ignore */
    }
    return initialLang;
  });

  const setLang = (next: Lang) => {
    setLangState(next);
    try {
      localStorage.setItem("shnas_lang", next);
    } catch {
      /* ignore */
    }
  };

  useEffect(() => {
    document.documentElement.lang = lang;
    document.documentElement.dir = lang === "fa" ? "rtl" : "ltr";
  }, [lang]);

  const value: I18nCtx = {
    lang,
    setLang,
    t: lang === "fa" ? fa : en,
  };

  return <Ctx.Provider value={value}>{children}</Ctx.Provider>;
}

export function useI18n(): I18nCtx {
  return useContext(Ctx);
}
