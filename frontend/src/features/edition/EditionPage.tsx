/**
 * /settings/edition, every reader (C12-F): the running edition, its
 * extension API level, the version and licence, one plain line about other
 * editions (in general terms, as tests/test_edition_names.py requires), and the plugins of the server's entry-point group:
 * name, package, version, level and status, with the reason under a refused
 * one. Nothing here asks for a licence or limits a feature (E-1); the
 * Community Edition with no plugin shows the designed "No plugins" state.
 */
import { Award, Ban, Blocks, CircleCheck, Info } from 'lucide-react';

import type { EditionOut, PluginOut } from '../../api/edition';
import { ErrorState } from '../../components/ui/ErrorState';
import { EmptyState } from '../../components/ui/EmptyState';
import { Skeleton, SkeletonGroup } from '../../components/ui/Skeleton';
import { fill } from '../../lib/format';
import { APP_VERSION, PRODUCT_NAME, strings } from '../../strings';
import { PageHeader } from '../shared/PageHeader';
import { SettingsNav } from '../settings/SettingsNav';
import { useEdition } from './queries';
import '../features.css';
import './edition.css';

function editionName(edition: string): string {
  return edition === 'community' ? strings.editionPage.community : fill(strings.editionPage.other, { name: `${edition.charAt(0).toUpperCase()}${edition.slice(1)}` });
}

function StatusBadge({ status }: { readonly status: PluginOut['status'] }) {
  const loaded = status === 'loaded';
  const Icon = loaded ? CircleCheck : Ban;
  return (
    <span className={`co-badge co-badge--sm ${loaded ? 'co-badge--success' : 'co-badge--warning'}`} data-testid="plugin-status">
      <Icon className="co-badge__icon" aria-hidden="true" size={12} strokeWidth={2.25} />
      <span className="co-badge__label">{strings.editionPage.status[status]}</span>
    </span>
  );
}

function EditionCard({ edition }: { readonly edition: EditionOut }) {
  const copy = strings.editionPage;
  return (
    <section className="co-card co-edition" aria-labelledby="edition-name" data-testid="edition-card">
      <div className="co-edition__hero">
        <span className="co-edition__tile">
          <img className="co-edition__mark" src="/brand/logo-mark-256x256.png" width={72} height={72} alt="" />
        </span>
        <div className="co-edition__heading">
          <p className="co-edition__product">{PRODUCT_NAME}</p>
          <h2 id="edition-name" className="co-edition__name">
            {editionName(edition.edition)}
          </h2>
          <p className="co-edition__lead">{copy.communityLead}</p>
        </div>
      </div>
      <dl className="co-edition__facts">
        <div className="co-edition__fact co-edition__fact--level">
          <dt>{copy.level}</dt>
          <dd className="tabular" data-testid="edition-level">
            {edition.extension_api_level}
          </dd>
        </div>
        <div className="co-edition__fact">
          <dt>{copy.version}</dt>
          <dd className="tabular">{APP_VERSION}</dd>
        </div>
        <div className="co-edition__fact">
          <dt>{copy.licence}</dt>
          <dd>{strings.licence}</dd>
        </div>
        <div className="co-edition__fact">
          <dt>{copy.plugins}</dt>
          <dd className="tabular">{edition.plugins.length}</dd>
        </div>
      </dl>
      <p className="co-edition__note" data-testid="edition-ee-line">
        <Info size={16} aria-hidden="true" />
        <span>{copy.otherEditions}</span>
      </p>
    </section>
  );
}

function PluginRow({ plugin }: { readonly plugin: PluginOut }) {
  const copy = strings.editionPage;
  const refused = plugin.status === 'refused';
  return (
    <li className={refused ? 'co-plugin co-plugin--refused' : 'co-plugin'} data-testid="plugin-row">
      <div className="co-plugin__head">
        <div className="co-plugin__name">
          <span className="co-plugin__title">{plugin.name}</span>
          {plugin.package && <span className="co-plugin__package mono">{plugin.package}</span>}
        </div>
        <StatusBadge status={plugin.status} />
      </div>
      <dl className="co-plugin__meta">
        <div>
          <dt>{copy.columns.version}</dt>
          <dd className="tabular">{plugin.version ?? <span className="co-summary__muted">{copy.unknown}</span>}</dd>
        </div>
        <div>
          <dt>{copy.columns.level}</dt>
          <dd className="tabular">{plugin.extension_api_level ?? <span className="co-summary__muted">{copy.unknown}</span>}</dd>
        </div>
        {!refused && plugin.ui_extensions.length > 0 && (
          <div className="co-plugin__pages">
            <dt>{copy.pages}</dt>
            <dd>
              {plugin.ui_extensions.map((page, index) => (
                <span key={page.id}>
                  {index > 0 && ', '}
                  {page.title} <span className="co-summary__muted">({copy.placement[page.placement]}{page.min_role === 'admin' ? copy.adminPage : ''})</span>
                </span>
              ))}
            </dd>
          </div>
        )}
      </dl>
      {refused && plugin.detail && (
        <div className="co-plugin__detail">
          <p className="co-plugin__detail-label">{copy.refusedBecause}</p>
          <p className="co-plugin__detail-text">{plugin.detail}</p>
        </div>
      )}
    </li>
  );
}

function PluginsCard({ edition }: { readonly edition: EditionOut }) {
  const copy = strings.editionPage;
  const loaded = edition.plugins.filter((plugin) => plugin.status === 'loaded').length;
  const refused = edition.plugins.length - loaded;
  return (
    <section className="co-card" aria-labelledby="edition-plugins-title" data-testid="plugins-card">
      <div className="co-card__head co-edition__plugins-head">
        <h2 id="edition-plugins-title" className="co-card__title">
          {copy.pluginsTitle}
        </h2>
        {edition.plugins.length > 0 && <p className="co-edition__count tabular">{fill(copy.pluginsCount, { loaded, refused })}</p>}
        <p className="co-card__lead">{copy.pluginsLead}</p>
      </div>
      {edition.plugins.length === 0 ? (
        <div className="co-edition__empty">
          <span className="co-edition__empty-icon" aria-hidden="true">
            <Blocks size={28} strokeWidth={1.75} />
          </span>
          <EmptyState visual="none" compact title={copy.noPlugins} description={fill(copy.noPluginsLead, { level: edition.extension_api_level })} />
        </div>
      ) : (
        <ul className="co-plugins" aria-label={copy.tableCaption}>
          {edition.plugins.map((plugin) => (
            <PluginRow key={plugin.name} plugin={plugin} />
          ))}
        </ul>
      )}
    </section>
  );
}

export function EditionPage() {
  const copy = strings.editionPage;
  const edition = useEdition();
  return (
    <div className="co-page">
      <PageHeader icon={Award} title={copy.title} lead={copy.lead} />
      <SettingsNav />
      {edition.isPending ? (
        <SkeletonGroup className="co-stack">
          <Skeleton height={260} radius="md" />
          <Skeleton height={200} radius="md" />
        </SkeletonGroup>
      ) : edition.isError ? (
        <ErrorState error={edition.error} onRetry={() => void edition.refetch()} retrying={edition.isFetching} />
      ) : (
        <div className="co-stack">
          <EditionCard edition={edition.data} />
          <PluginsCard edition={edition.data} />
        </div>
      )}
    </div>
  );
}
