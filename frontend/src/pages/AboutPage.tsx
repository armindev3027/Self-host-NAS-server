import { ArrowUpRight, BookOpen, Github, History, ServerCog } from "lucide-react";
import { HostReadiness } from "../components/HostReadiness";
import { HubUpgrade } from "../components/HubUpgrade";
import { useI18n } from "../i18n";
import { PROJECT_URL, RELEASES_URL, UPGRADE_GUIDE } from "../utils/projectLinks";

export function AboutPage({ appName, version, owner }: { appName: string; version?: string | null; owner: boolean }) {
  const { t } = useI18n();
  const links = [
    { href: PROJECT_URL, label: t.about.project, icon: Github },
    { href: version ? RELEASES_URL + "/tag/v" + encodeURIComponent(version) : RELEASES_URL,
      label: version ? t.about.releaseNotes : t.about.releases, icon: History },
    { href: UPGRADE_GUIDE, label: t.about.guide, icon: BookOpen },
  ];

  return <>
    <div className="page-head">
      <div>
        <h1 className="page-title">{t.nav.about}</h1>
        <p className="page-sub">{appName}</p>
      </div>
    </div>

    <section className="card about-hero" aria-label={t.about.installedVersion}>
      <div className="about-release">
        <span className="hero-symbol" aria-hidden="true"><ServerCog size={25} /></span>
        <div>
          <div className="field-hint">{t.about.installedVersion}</div>
          {version ? <strong className="about-version mono ltr">v{version}</strong>
            : <strong>{t.about.versionUnavailable}</strong>}
        </div>
      </div>
      <nav className="about-links" aria-label={t.about.resources}>
        {links.map(({ href, label, icon: Icon }) => <a key={href} className="btn btn-sm"
          href={href} target="_blank" rel="noopener noreferrer">
          <Icon size={15} aria-hidden="true" />
          {label}
          <ArrowUpRight size={13} aria-hidden="true" />
        </a>)}
      </nav>
    </section>
    {owner ? <div className="about-checks"><HubUpgrade knownVersion={version} /><HostReadiness /></div>
      : <section className="card"><p className="field-hint">{t.about.ownerOnly}</p></section>}
  </>;
}
