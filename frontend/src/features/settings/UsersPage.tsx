/**
 * /settings/users, admin only (C11-F): every account with its role, state
 * (active, disabled, locked until a time) and creation date; Add user; row
 * actions to change the role, disable or enable, set a new password and
 * delete; after a disable or delete, the API tokens that user made and that
 * still work, with the way to revoke them (C11-S finding 4). The signed-in
 * admin cannot demote, disable or delete themselves here; the server stays the authority and its refusal (the last admin, for
 * example) is shown as its own sentence. A technician, and any 403 from the
 * API, gets the designed "Admins only" state.
 */
import { Ban, CircleCheck, KeyRound, ShieldCheck, Trash2, UserPlus, Users, Wrench } from 'lucide-react';
import { useMemo, useState } from 'react';

import type { Me } from '../../api/auth';
import type { UserOut } from '../../api/users';
import { useAuth } from '../../auth/useAuth';
import { ActionMenu, type ActionItem } from '../../components/ui/ActionMenu';
import { Button } from '../../components/ui/Button';
import { DataTable } from '../../components/ui/DataTable';
import type { DataTableColumn } from '../../components/ui/dataTableUtils';
import { useToast } from '../../components/ui/useToast';
import { fill, formatDate } from '../../lib/format';
import { strings } from '../../strings';
import { ConfirmDialog } from '../shared/ConfirmDialog';
import { PageHeader } from '../shared/PageHeader';
import { errorSentence, isStatus } from '../shared/errors';
import { RoleBadge, UserStateBadge } from './AccessBadges';
import { userState } from './access';
import { AdminOnlyState } from './AdminOnlyState';
import { SettingsNav } from './SettingsNav';
import { TokensLeftDialog, type TokensLeftResult } from './TokensLeftDialog';
import { AddUserDialog, PasswordDialog } from './UserDialogs';
import { useDeleteUser, useUpdateUser, useUserList } from './accessQueries';
import '../features.css';

type Pending = { readonly kind: 'role' | 'disable' | 'delete'; readonly user: UserOut };

export function UsersPage() {
  const { user } = useAuth();
  if (!user || user.role !== 'admin') {
    return <AdminOnlyPage />;
  }
  return <UsersScreen me={user} />;
}

function AdminOnlyPage() {
  return (
    <div className="co-page">
      <PageHeader icon={Users} title={strings.users.title} lead={strings.users.lead} />
      <SettingsNav />
      <AdminOnlyState lead={strings.adminOnly.usersLead} />
    </div>
  );
}

function UsersScreen({ me }: { readonly me: Me }) {
  const { toast } = useToast();
  const list = useUserList();
  const update = useUpdateUser();
  const remove = useDeleteUser();
  const [adding, setAdding] = useState(false);
  const [pending, setPending] = useState<Pending | null>(null);
  const [pendingError, setPendingError] = useState<string | null>(null);
  const [passwordFor, setPasswordFor] = useState<UserOut | null>(null);
  const [tokensLeft, setTokensLeft] = useState<TokensLeftResult | null>(null);
  const users = useMemo(() => list.data?.pages.flatMap((page) => page.items) ?? [], [list.data]);

  if (isStatus(list.error, 403)) {
    return <AdminOnlyPage />;
  }

  const ask = (kind: Pending['kind'], target: UserOut) => {
    setPendingError(null);
    setPending({ kind, user: target });
  };

  const enable = async (target: UserOut) => {
    try {
      await update.mutateAsync({ userId: target.id, body: { disabled: false } });
      toast({ tone: 'success', title: strings.users.enabled, description: target.email });
    } catch (caught) {
      toast({ tone: 'danger', title: strings.users.enableFailed, description: errorSentence(caught) });
    }
  };

  const confirm = async () => {
    if (!pending) {
      return;
    }
    const target = pending.user;
    setPendingError(null);
    try {
      if (pending.kind === 'role') {
        await update.mutateAsync({ userId: target.id, body: { role: target.role === 'admin' ? 'technician' : 'admin' } });
        toast({ tone: 'success', title: strings.users.roleChanged, description: target.email });
      } else {
        // The answer names the tokens this user made that still work; when
        // there are any, the result dialog says so instead of a toast.
        const kind = pending.kind;
        const answer = kind === 'disable' ? await update.mutateAsync({ userId: target.id, body: { disabled: true } }) : await remove.mutateAsync(target.id);
        if (answer.active_tokens.length > 0) {
          setTokensLeft({ kind, email: target.email, tokens: answer.active_tokens });
        } else {
          toast({ tone: 'success', title: kind === 'disable' ? strings.users.disabled : strings.users.deleted, description: target.email });
        }
      }
      setPending(null);
    } catch (caught) {
      setPendingError(errorSentence(caught));
    }
  };

  const menuFor = (target: UserOut): readonly ActionItem[] => {
    // The UI never offers the signed-in admin a way to lock themselves out.
    const self = target.id === me.id;
    const toAdmin = target.role !== 'admin';
    return [
      {
        id: 'role',
        label: toAdmin ? strings.users.makeAdmin : strings.users.makeTechnician,
        icon: toAdmin ? <ShieldCheck size={16} /> : <Wrench size={16} />,
        disabled: self,
        onSelect: () => ask('role', target),
      },
      target.disabled
        ? { id: 'enable', label: strings.users.enable, icon: <CircleCheck size={16} />, onSelect: () => void enable(target) }
        : { id: 'disable', label: strings.users.disable, icon: <Ban size={16} />, disabled: self, onSelect: () => ask('disable', target) },
      { id: 'password', label: strings.users.setPassword, icon: <KeyRound size={16} />, onSelect: () => setPasswordFor(target) },
      { id: 'delete', label: strings.users.delete, icon: <Trash2 size={16} />, tone: 'danger', separatorBefore: true, disabled: self, onSelect: () => ask('delete', target) },
    ];
  };

  const columns: DataTableColumn<UserOut>[] = [
    {
      id: 'email',
      header: strings.users.columns.email,
      sortValue: (row) => row.email,
      cell: (row) => (
        <span className="co-user-cell">
          <span className="co-user-cell__avatar" aria-hidden="true">
            {row.email.slice(0, 1).toUpperCase()}
          </span>
          <span className="co-cell-title">
            <span className="co-cell-title__name co-user-cell__email" title={row.email}>
              {row.email}
            </span>
            {row.id === me.id && (
              <span className="co-cell-title__sub" title={strings.users.selfLocked}>
                <span className="co-chip co-user-cell__you">{strings.users.you}</span>
              </span>
            )}
          </span>
        </span>
      ),
    },
    { id: 'role', header: strings.users.columns.role, sortValue: (row) => row.role, cell: (row) => <RoleBadge role={row.role} /> },
    { id: 'state', card: 'state', header: strings.users.columns.state, sortValue: (row) => userState(row), cell: (row) => <UserStateBadge user={row} /> },
    { id: 'created', header: strings.users.columns.created, sortValue: (row) => row.created_at, numeric: true, cell: (row) => <span className="co-nowrap">{formatDate(row.created_at)}</span> },
    {
      id: 'actions',
      header: <span className="sr-only">{strings.users.columns.actions}</span>,
      align: 'end',
      width: '56px',
      cell: (row) => (
        <span className="co-cell-actions">
          <ActionMenu label={fill(strings.users.actionsFor, { name: row.email })} items={menuFor(row)} />
        </span>
      ),
    },
  ];

  const count = users.length;
  const lead = list.isSuccess && count > 0
    ? list.hasNextPage
      ? fill(strings.users.countMore, { count })
      : count === 1
        ? strings.users.countOne
        : fill(strings.users.count, { count })
    : strings.users.lead;

  const addButton = (
    <Button variant="primary" iconStart={<UserPlus size={16} />} onClick={() => setAdding(true)}>
      {strings.users.add}
    </Button>
  );

  const target = pending?.user;
  const toAdmin = target?.role !== 'admin';

  return (
    <div className="co-page">
      <PageHeader icon={Users} title={strings.users.title} lead={lead} actions={addButton} />
      <SettingsNav />

      <DataTable
        tableId="users"
        caption={strings.users.tableCaption}
        columns={columns}
        rows={users}
        getRowId={(row) => row.id}
        loading={list.isPending}
        error={list.isError ? list.error : undefined}
        onRetry={() => void list.refetch()}
        retrying={list.isFetching}
        defaultSort={{ column: 'email', direction: 'asc' }}
        minWidth={680}
        skeletonRows={4}
        emptyTitle={strings.users.emptyTitle}
        emptyDescription={strings.users.emptyLead}
        emptyAction={addButton}
      />
      {list.hasNextPage && (
        <div className="co-list-foot">
          <Button variant="secondary" onClick={() => void list.fetchNextPage()} loading={list.isFetchingNextPage}>
            {strings.common.loadMore}
          </Button>
        </div>
      )}

      <AddUserDialog open={adding} onOpenChange={setAdding} />
      <PasswordDialog target={passwordFor} onClose={() => setPasswordFor(null)} />
      <TokensLeftDialog result={tokensLeft} onClose={() => setTokensLeft(null)} />
      <ConfirmDialog
        open={pending !== null}
        onOpenChange={(open) => {
          if (!open) {
            setPending(null);
          }
        }}
        title={
          pending?.kind === 'role'
            ? fill(strings.users.roleTitle, { name: target?.email ?? '' })
            : pending?.kind === 'disable'
              ? fill(strings.users.disableTitle, { name: target?.email ?? '' })
              : fill(strings.users.deleteTitle, { name: target?.email ?? '' })
        }
        description={
          pending?.kind === 'role'
            ? toAdmin
              ? strings.users.roleToAdminLead
              : strings.users.roleToTechnicianLead
            : pending?.kind === 'disable'
              ? strings.users.disableLead
              : strings.users.deleteLead
        }
        confirmLabel={pending?.kind === 'role' ? strings.users.roleConfirm : pending?.kind === 'disable' ? strings.users.disableConfirm : strings.common.delete}
        loadingLabel={pending?.kind === 'role' ? strings.users.roleChanging : pending?.kind === 'disable' ? strings.users.disabling : strings.common.deleting}
        tone={pending?.kind === 'delete' ? 'danger' : 'default'}
        busy={update.isPending || remove.isPending}
        error={pendingError}
        onConfirm={() => void confirm()}
      />
    </div>
  );
}
