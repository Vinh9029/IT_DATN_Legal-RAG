import { supabase } from '@/lib/supabase';
import type {
  ChatMessage,
  ChatThread,
  MessageBranch,
  SubThreadItem,
  ToolCallInfo,
  VerboseRAGInfo,
} from '@/lib/session-store';

interface ThreadRow {
  id: string;
  user_id: string;
  title: string;
  is_pinned: boolean | null;
  theme_bg: string | null;
  created_at: string;
}

interface StoredVerbosePayload extends VerboseRAGInfo {
  _meta?: {
    thinkingContent?: string;
    modelUsed?: string;
    toolCalls?: ToolCallInfo[];
  };
}

interface MessageRow {
  id: string;
  thread_id: string;
  user_id: string;
  parent_message_id: string | null;
  sender: 'user' | 'assistant';
  content: string;
  verbose_info: StoredVerbosePayload | null;
  timestamp: string;
}

interface SubThreadRow {
  id: string;
  parent_message_id: string;
  thread_id: string;
  user_id: string;
  title: string;
  created_at: string;
}

function formatTime(iso?: string | null): string {
  if (!iso) {
    return new Date().toLocaleTimeString('vi-VN', { hour: '2-digit', minute: '2-digit' });
  }
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  return d.toLocaleTimeString('vi-VN', { hour: '2-digit', minute: '2-digit' });
}

function packVerboseInfo(msg: ChatMessage | SubThreadItem): StoredVerbosePayload | null {
  const verbose = 'verboseInfo' in msg ? msg.verboseInfo : undefined;
  const hasMeta = !!(msg.thinkingContent || msg.modelUsed || (msg.toolCalls && msg.toolCalls.length > 0));
  if (!verbose && !hasMeta) return null;

  const payload: StoredVerbosePayload = {
    ...(verbose ?? { topKDocs: [] }),
  };
  if (hasMeta) {
    payload._meta = {
      ...(msg.thinkingContent ? { thinkingContent: msg.thinkingContent } : {}),
      ...(msg.modelUsed ? { modelUsed: msg.modelUsed } : {}),
      ...(msg.toolCalls && msg.toolCalls.length > 0 ? { toolCalls: msg.toolCalls } : {}),
    };
  }
  return payload;
}

function unpackMessage(row: MessageRow): ChatMessage {
  const raw = row.verbose_info;
  const meta = raw?._meta;
  let verboseInfo: VerboseRAGInfo | undefined;
  if (raw) {
    const { _meta: _ignored, ...rest } = raw;
    if (
      (rest.topKDocs && rest.topKDocs.length > 0) ||
      rest.evolvedQuery ||
      rest.timeTaken !== undefined ||
      rest.stageTimings ||
      rest.citationReport
    ) {
      verboseInfo = rest;
    }
  }

  return {
    id: row.id,
    sender: row.sender,
    content: row.content,
    timestamp: formatTime(row.timestamp),
    ...(verboseInfo ? { verboseInfo } : {}),
    ...(meta?.thinkingContent ? { thinkingContent: meta.thinkingContent } : {}),
    ...(meta?.modelUsed ? { modelUsed: meta.modelUsed } : {}),
    ...(meta?.toolCalls ? { toolCalls: meta.toolCalls } : {}),
  };
}

/**
 * Tải toàn bộ threads, messages và sub_threads của người dùng đang đăng nhập từ Supabase.
 */
export async function fetchUserThreadsFromSupabase(userId: string): Promise<ChatThread[]> {
  const [threadsRes, messagesRes, subThreadsRes] = await Promise.all([
    supabase
      .from('threads')
      .select('id, user_id, title, is_pinned, theme_bg, created_at')
      .eq('user_id', userId)
      .order('is_pinned', { ascending: false })
      .order('created_at', { ascending: false }),
    supabase
      .from('messages')
      .select('id, thread_id, user_id, parent_message_id, sender, content, verbose_info, timestamp')
      .eq('user_id', userId)
      .order('timestamp', { ascending: true }),
    supabase
      .from('sub_threads')
      .select('id, parent_message_id, thread_id, user_id, title, created_at')
      .eq('user_id', userId)
      .order('created_at', { ascending: true }),
  ]);

  if (threadsRes.error) throw threadsRes.error;
  if (messagesRes.error) throw messagesRes.error;
  if (subThreadsRes.error) throw subThreadsRes.error;

  const threadRows = (threadsRes.data ?? []) as ThreadRow[];
  const messageRows = (messagesRes.data ?? []) as MessageRow[];
  const subThreadRows = (subThreadsRes.data ?? []) as SubThreadRow[];

  const subThreadByParent = new Map<string, SubThreadRow>();
  for (const st of subThreadRows) {
    subThreadByParent.set(st.parent_message_id, st);
  }

  const branchMsgsByParent = new Map<string, SubThreadItem[]>();
  const mainMsgsByThread = new Map<string, ChatMessage[]>();

  for (const row of messageRows) {
    const parsed = unpackMessage(row);
    if (row.parent_message_id) {
      const list = branchMsgsByParent.get(row.parent_message_id) ?? [];
      list.push({
        id: parsed.id,
        sender: parsed.sender,
        content: parsed.content,
        timestamp: parsed.timestamp,
        ...(parsed.thinkingContent ? { thinkingContent: parsed.thinkingContent } : {}),
        ...(parsed.modelUsed ? { modelUsed: parsed.modelUsed } : {}),
        ...(parsed.toolCalls ? { toolCalls: parsed.toolCalls } : {}),
      });
      branchMsgsByParent.set(row.parent_message_id, list);
    } else {
      const list = mainMsgsByThread.get(row.thread_id) ?? [];
      list.push(parsed);
      mainMsgsByThread.set(row.thread_id, list);
    }
  }

  return threadRows.map((t) => {
    const mainMsgs = (mainMsgsByThread.get(t.id) ?? []).map((msg) => {
      const st = subThreadByParent.get(msg.id);
      const subMsgs = branchMsgsByParent.get(msg.id) ?? [];
      if (!st && subMsgs.length === 0) return msg;

      const branch: MessageBranch = {
        id: st?.id ?? `branch-${msg.id}`,
        parentMessageId: msg.id,
        title: st?.title ?? (msg.content.split('\n')[0].replace(/[#*`]/g, '').trim().slice(0, 60) || 'Nhánh thảo luận'),
        parentSnippet: msg.content.slice(0, 220),
        messages: subMsgs,
        createdAt: formatTime(st?.created_at),
      };
      return { ...msg, branch };
    });

    const themeBg = (['default', 'dark', 'ivory', 'grid'].includes(t.theme_bg ?? '')
      ? t.theme_bg
      : 'default') as ChatThread['themeBg'];

    return {
      id: t.id,
      title: t.title,
      createdAt: formatTime(t.created_at),
      messages: mainMsgs,
      isPinned: !!t.is_pinned,
      themeBg,
    };
  });
}

export async function syncUpsertThread(userId: string, thread: ChatThread): Promise<void> {
  const { error } = await supabase.from('threads').upsert(
    {
      id: thread.id,
      user_id: userId,
      title: thread.title,
      is_pinned: !!thread.isPinned,
      theme_bg: thread.themeBg ?? 'default',
    },
    { onConflict: 'id' },
  );
  if (error) console.error('[Supabase] syncUpsertThread error:', error);
}

export async function syncRenameThread(userId: string, threadId: string, title: string): Promise<void> {
  const { error } = await supabase
    .from('threads')
    .update({ title })
    .eq('id', threadId)
    .eq('user_id', userId);
  if (error) console.error('[Supabase] syncRenameThread error:', error);
}

export async function syncTogglePinThread(userId: string, threadId: string, isPinned: boolean): Promise<void> {
  const { error } = await supabase
    .from('threads')
    .update({ is_pinned: isPinned })
    .eq('id', threadId)
    .eq('user_id', userId);
  if (error) console.error('[Supabase] syncTogglePinThread error:', error);
}

export async function syncUpdateThreadTheme(
  userId: string,
  threadId: string,
  themeBg: NonNullable<ChatThread['themeBg']>,
): Promise<void> {
  const { error } = await supabase
    .from('threads')
    .update({ theme_bg: themeBg })
    .eq('id', threadId)
    .eq('user_id', userId);
  if (error) console.error('[Supabase] syncUpdateThreadTheme error:', error);
}

export async function syncDeleteThread(userId: string, threadId: string): Promise<void> {
  const { error } = await supabase
    .from('threads')
    .delete()
    .eq('id', threadId)
    .eq('user_id', userId);
  if (error) console.error('[Supabase] syncDeleteThread error:', error);
}

export async function syncUpsertMessage(
  userId: string,
  threadId: string,
  msg: ChatMessage | SubThreadItem,
  parentMessageId: string | null = null,
): Promise<void> {
  const { error } = await supabase.from('messages').upsert(
    {
      id: msg.id,
      thread_id: threadId,
      user_id: userId,
      parent_message_id: parentMessageId,
      sender: msg.sender,
      content: msg.content,
      verbose_info: packVerboseInfo(msg),
      timestamp: new Date().toISOString(),
    },
    { onConflict: 'id' },
  );
  if (error) console.error('[Supabase] syncUpsertMessage error:', error);
}

export async function syncDeleteMessage(userId: string, messageId: string): Promise<void> {
  const { error } = await supabase
    .from('messages')
    .delete()
    .eq('id', messageId)
    .eq('user_id', userId);
  if (error) console.error('[Supabase] syncDeleteMessage error:', error);
}

export async function syncUpsertSubThread(
  userId: string,
  threadId: string,
  branch: MessageBranch,
): Promise<void> {
  const { error } = await supabase.from('sub_threads').upsert(
    {
      id: branch.id,
      parent_message_id: branch.parentMessageId,
      thread_id: threadId,
      user_id: userId,
      title: branch.title,
    },
    { onConflict: 'id' },
  );
  if (error) console.error('[Supabase] syncUpsertSubThread error:', error);
}
