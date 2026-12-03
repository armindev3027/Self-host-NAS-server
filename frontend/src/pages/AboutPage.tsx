import { ArrowUpRight, BookOpen, Github, History, ServerCog, ShieldCheck } from "lucide-react";
import { HostReadiness } from "../components/HostReadiness";
import { HubUpgrade } from "../components/HubUpgrade";
import { ManagementHeader, ManagementSection } from "../components/ManagementLayout";
import { useI18n } from "../i18n";
import { PROJECT_URL, RELEASES_URL, UPGRADE_GUIDE } from "../utils/projectLinks";

export function AboutPage({ appName, version, owner }: { appName: string; version?: string | null; owner: boolean }) {
  const { lang, t } = useI18n();
  const fa = lang === "fa";
  const links = [
    { href: version ? RELEASES_URL + "/tag/v" + encodeURIComponent(version) : RELEASES_URL,
      label: version ? t.about.releaseNotes : t.about.releases, icon: History },
    { href: UPGRADE_GUIDE, label: t.about.guide, icon: BookOpen },
    { href: PROJECT_URL, label: t.about.project, icon: Github },
  ];

  return (
    <div className="management-page">
      <ManagementHeader
        title={t.nav.about}
        icon={ServerCog}
        description={<>
          <bdi>{appName}</bdi>
          {" · "}{version ? <>{t.about.installedVersion} <bdi className="mono">v{version}</bdi></> : t.about.versionUnavailable}
        </>}
      />
      {owner
        ? <>
          <HubUpgrade knownVersion={version} />
          <ManagementSection title={fa ? "آمادگی سرور برای ارتقا" : "Host readiness"} icon={ShieldCheck}>
            <HostReadiness compact />
          </ManagementSection>
        </>
        : <p className="field-hint">{fa ? "ارتقا با حساب مالک انجام می‌شود." : "Only the owner can upgrade the NAS."}</p>}
      <nav className="card about-resources" aria-label={t.about.resources}>
        <h2 className="card-title">{t.about.resources}</h2>
        <ul className="nav-list">
          {links.map(({ href, label, icon: Icon }) => (
            <li key={href}>
              <a className="nav-btn" href={href} target="_blank" rel="noopener noreferrer">
                <Icon size={16} aria-hidden="true" />
                <span>{label}</span>
                <ArrowUpRight size={14} aria-hidden="true" />
              </a>
            </li>
          ))}
        </ul>
      </nav>
    </div>
  );
}
