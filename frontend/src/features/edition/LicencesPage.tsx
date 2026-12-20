/**
 * /settings/licences, every reader (C12-F, legal R-3): the licence notices
 * of the install from GET /api/v1/edition/licences, LICENSE, NOTICE and, in
 * the container image, THIRD_PARTY_NOTICES. A file the server did not find
 * is simply absent. Each text is escaped mono text that wraps inside its own
 * focusable, scrolling panel, so the page never scrolls sideways; a list of
 * in-page links and a way back to it keep the long third-party text
 * navigable.
 */
import { ArrowUp, FileText, ScrollText } from 'lucide-react';

import type { LicenceNotice } from '../../api/edition';
import { ErrorState } from '../../components/ui/ErrorState';
import { EmptyState } from '../../components/ui/EmptyState';
import { Skeleton, SkeletonGroup } from '../../components/ui/Skeleton';
import { fill } from '../../lib/format';
import { strings } from '../../strings';
import { PageHeader } from '../shared/PageHeader';
import { SettingsNav } from '../settings/SettingsNav';
import { useLicences } from './queries';
import '../features.css';
import './edition.css';

const CONTENTS_ID = 'licences-contents';

function noticeId(notice: LicenceNotice): string {
  return `licence-${notice.name.toLowerCase().replace(/_/g, '-')}`;
}

function lineCount(text: string): number {
  const trimmed = text.replace(/\n+$/, '');
  return trimmed === '' ? 0 : trimmed.split('\n').length;
}

function linesWords(count: number): string {
  return count === 1 ? strings.licences.lineOne : fill(strings.licences.lines, { count: count.toLocaleString('en-GB') });
}

/** Scrolls to the heading and moves the focus there, without changing the
 *  address (the router owns it). */
function jump(event: React.MouseEvent<HTMLAnchorElement>, id: string) {
  const target = document.getElementById(id);
  if (!target) {
    return;
  }
  event.preventDefault();
  target.scrollIntoView({ block: 'start' });
  target.focus({ preventScroll: true });
}

function Contents({ notices }: { readonly notices: readonly LicenceNotice[] }) {
  const copy = strings.licences;
  return (
    <nav className="co-card co-licences__contents" aria-labelledby={CONTENTS_ID}>
      <h2 id={CONTENTS_ID} className="co-card__title" tabIndex={-1}>
        {copy.contents}
      </h2>
      <ol className="co-licences__toc">
        {notices.map((notice) => (
          <li key={notice.name}>
            <a href={`#${noticeId(notice)}`} className="co-licences__toc-link" onClick={(event) => jump(event, noticeId(notice))}>
              <FileText size={16} aria-hidden="true" />
              <span className="co-licences__toc-name mono">{notice.name}</span>
              <span className="co-licences__toc-about">{copy.about[notice.name]}</span>
              <span className="co-licences__toc-lines tabular">{linesWords(lineCount(notice.text))}</span>
            </a>
          </li>
        ))}
      </ol>
    </nav>
  );
}

function Notice({ notice, withTop }: { readonly notice: LicenceNotice; readonly withTop: boolean }) {
  const copy = strings.licences;
  const id = noticeId(notice);
  return (
    <section className="co-card co-licences__notice" aria-labelledby={id} data-testid="licence-notice">
      <div className="co-licences__head">
        <div className="co-card__head">
          <h2 id={id} className="co-card__title co-licences__name mono" tabIndex={-1}>
            {notice.name}
          </h2>
          <p className="co-card__lead">
            {copy.about[notice.name]} <span aria-hidden="true">·</span> <span className="tabular">{linesWords(lineCount(notice.text))}</span>
          </p>
        </div>
        {withTop && (
          <a href={`#${CONTENTS_ID}`} className="co-licences__top" onClick={(event) => jump(event, CONTENTS_ID)}>
            <ArrowUp size={14} aria-hidden="true" />
            {copy.toTop}
          </a>
        )}
      </div>
      <div className="co-raw co-licences__text" tabIndex={0} role="region" aria-label={fill(copy.textLabel, { name: notice.name })}>
        <pre className="co-raw__pre">{notice.text}</pre>
      </div>
    </section>
  );
}

export function LicencesPage() {
  const copy = strings.licences;
  const licences = useLicences();
  const notices = licences.data ?? [];
  return (
    <div className="co-page">
      <PageHeader icon={ScrollText} title={copy.title} lead={copy.lead} />
      <SettingsNav />
      {licences.isPending ? (
        <SkeletonGroup className="co-stack">
          <Skeleton height={120} radius="md" />
          <Skeleton height={360} radius="md" />
        </SkeletonGroup>
      ) : licences.isError ? (
        <ErrorState error={licences.error} onRetry={() => void licences.refetch()} retrying={licences.isFetching} />
      ) : notices.length === 0 ? (
        <div className="co-card">
          <EmptyState visual="mark" title={copy.emptyTitle} description={copy.emptyLead} />
        </div>
      ) : (
        <div className="co-stack">
          {notices.length > 1 && <Contents notices={notices} />}
          {notices.map((notice) => (
            <Notice key={notice.name} notice={notice} withTop={notices.length > 1} />
          ))}
        </div>
      )}
    </div>
  );
}
