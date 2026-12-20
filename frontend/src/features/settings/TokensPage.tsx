/**
 * /settings/tokens, admin only (C11-F): every API token with its scope,
 * creator, creation and last use, active or revoked; New token (label and
 * scope, then the value shown once, see TokenDialog); Revoke with a confirm.
 * A revoked token stays listed as revoked. A technician, and any 403 from
 * the API, gets the designed "Admins only" state.
 */
import { Ban, KeyRound, Plus } from 'lucide-react';
import { useMemo, useState } from 'react';

import type { TokenOut } from '../../api/users';
import { useAuth } from '../../auth/useAuth';
import { Button } from '../../components/ui/Button';
import { DataTable } from '../../components/ui/DataTable';
import type { DataTableColumn } from '../../components/ui/dataTableUtils';
import { useToast } from '../../components/ui/useToast';
import { fill, formatDateTime, formatShortDateTime } from '../../lib/format';
import { strings } from '../../strings';
import { ConfirmDialog } from '../shared/ConfirmDialog';
import { PageHeader } from '../shared/PageHeader';
import { errorSentence, isStatus } from '../shared/errors';
import { ScopeBadge, TokenStateBadge } from './AccessBadges';
import { AdminOnlyState } from './AdminOnlyState';
import { SettingsNav } from './SettingsNav';
import { TokenDialog } from './TokenDialog';
import { useRevokeToken, useTokenList, useUserOptions } from './accessQueries';
import '../features.css';

export function TokensPage() {
  const { user } = useAuth();
  if (!user || user.role !== 'admin') {
    return <AdminOnlyPage />;
  }
  return <TokensScreen />;
}

function AdminOnlyPage() {
  return (
    <div className="co-page">
      <PageHeader icon={KeyRound} title={strings.tokens.title} lead={strings.tokens.lead} />
      <SettingsNav />
      <AdminOnlyState lead={strings.adminOnly.tokensLead} />
    </div>
  );
}

function TokensScreen() {
  const { toast } = useToast();
  const list = useTokenList();
  const people = useUserOptions();
  const revoke = useRevokeToken();
  const [creating, setCreating] = useState(false);
  const [target, setTarget] = useState<TokenOut | null>(null);
  const [revokeError, setRevokeError] = useState<string | null>(null);
  const tokens = useMemo(() => list.data?.pages.flatMap((page) => page.items) ?? [], [list.data]);
  const emails = useMemo(() => new Map((people.data ?? []).map((person) => [person.id, person.email])), [people.data]);

  if (isStatus(list.error, 403)) {
    return <AdminOnlyPage />;
  }

  const creatorOf = (token: TokenOut): string =>
    token.created_by === null ? strings.tokens.deletedUser : (emails.get(token.created_by) ?? (people.isPending ? '' : strings.tokens.unknownUser));

  const confirmRevoke = async () => {
    if (!target) {
      return;
    }
    setRevokeError(null);
    try {
      await revoke.mutateAsync(target.id);
      toast({ tone: 'success', title: strings.tokens.revoked, description: target.label });
      setTarget(null);
    } catch (caught) {
      setRevokeError(errorSentence(caught));
    }
  };

  const columns: DataTableColumn<TokenOut>[] = [
    {
      id: 'label',
      header: strings.tokens.columns.label,
      sortValue: (row) => row.label,
      cell: (row) => (
        <span className="co-cell-title co-token-label">
          <span className={row.revoked_at ? 'co-cell-title__name co-token-cell--revoked' : 'co-cell-title__name'}>{row.label}</span>
        </span>
      ),
    },
    { id: 'scope', header: strings.tokens.columns.scope, sortValue: (row) => row.scope, cell: (row) => <ScopeBadge scope={row.scope} /> },
    {
      id: 'createdBy',
      header: strings.tokens.columns.createdBy,
      sortValue: creatorOf,
      // An address may wrap: kept on one line it pushed the table 9 px past
      // its frame at 1440 px.
      cell: (row) => <span className={row.created_by === null ? 'co-cell-muted co-cell-sender' : 'co-cell-sender'}>{creatorOf(row)}</span>,
    },
    { id: 'created', header: strings.tokens.columns.created, sortValue: (row) => row.created_at, numeric: true, cell: (row) => <span className="co-nowrap">{formatShortDateTime(row.created_at)}</span> },
    {
      id: 'lastUsed',
      header: strings.tokens.columns.lastUsed,
      sortValue: (row) => row.last_used_at ?? '',
      numeric: true,
      cell: (row) => (row.last_used_at ? <span className="co-nowrap">{formatShortDateTime(row.last_used_at)}</span> : <span className="co-cell-muted">{strings.tokens.neverUsed}</span>),
    },
    {
      id: 'state',
      card: 'state',
      header: strings.tokens.columns.state,
      sortValue: (row) => (row.revoked_at ? 1 : 0),
      cell: (row) => (
        <span className="co-cell-title">
          <span>
            <TokenStateBadge token={row} />
          </span>
          {row.revoked_at && (
            <span className="co-cell-title__sub co-nowrap" title={formatDateTime(row.revoked_at)}>
              {formatShortDateTime(row.revoked_at)}
            </span>
          )}
        </span>
      ),
    },
    {
      id: 'actions',
      header: <span className="sr-only">{strings.tokens.columns.actions}</span>,
      align: 'end',
      width: '112px',
      cell: (row) =>
        row.revoked_at ? null : (
          <Button
            size="sm"
            variant="ghost"
            className="co-token-revoke"
            iconStart={<Ban size={14} />}
            aria-label={fill(strings.tokens.revokeFor, { name: row.label })}
            onClick={() => {
              setRevokeError(null);
              setTarget(row);
            }}
          >
            {strings.tokens.revoke}
          </Button>
        ),
    },
  ];

  const count = tokens.length;
  const active = tokens.filter((token) => !token.revoked_at).length;
  const lead = list.isSuccess && count > 0
    ? list.hasNextPage
      ? fill(strings.tokens.countMore, { count })
      : fill(count === 1 ? strings.tokens.countOne : strings.tokens.count, { count, active })
    : strings.tokens.lead;

  const newButton = (
    <Button variant="primary" iconStart={<Plus size={16} />} onClick={() => setCreating(true)}>
      {strings.tokens.new}
    </Button>
  );

  return (
    <div className="co-page">
      <PageHeader icon={KeyRound} title={strings.tokens.title} lead={lead} actions={newButton} />
      <SettingsNav />

      <DataTable
        tableId="tokens"
        caption={strings.tokens.tableCaption}
        columns={columns}
        rows={tokens}
        getRowId={(row) => row.id}
        loading={list.isPending}
        error={list.isError ? list.error : undefined}
        onRetry={() => void list.refetch()}
        retrying={list.isFetching}
        defaultSort={{ column: 'created', direction: 'desc' }}
        minWidth={1000}
        skeletonRows={4}
        emptyTitle={strings.tokens.emptyTitle}
        emptyDescription={strings.tokens.emptyLead}
        emptyAction={newButton}
      />
      {list.hasNextPage && (
        <div className="co-list-foot">
          <Button variant="secondary" onClick={() => void list.fetchNextPage()} loading={list.isFetchingNextPage}>
            {strings.common.loadMore}
          </Button>
        </div>
      )}

      <TokenDialog open={creating} onOpenChange={setCreating} />
      <ConfirmDialog
        open={target !== null}
        onOpenChange={(open) => {
          if (!open) {
            setTarget(null);
          }
        }}
        title={fill(strings.tokens.revokeTitle, { name: target?.label ?? '' })}
        description={strings.tokens.revokeLead}
        confirmLabel={strings.tokens.revokeConfirm}
        loadingLabel={strings.tokens.revoking}
        tone="danger"
        busy={revoke.isPending}
        error={revokeError}
        onConfirm={() => void confirmRevoke()}
      />
    </div>
  );
}
