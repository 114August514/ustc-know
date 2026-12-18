import { Button, LinearProgress } from "@mui/material";
import { queryOptions, useInfiniteQuery, useQuery } from "@tanstack/react-query";
import { errorText, formatLabel, readAttachments, readDocument, type Context } from "./api";

export function readerQuery(context: Context, id: string) {
  return queryOptions({
    queryKey: ["document", context.backend, context.snapshot_id, id],
    queryFn: ({ signal }) => readDocument(context, id, signal),
    staleTime: Infinity,
  });
}

interface Props {
  context: Context;
  id: string;
  onOpen: (id: string) => void;
}

export function LinkedNotice({ context, id, onOpen, kind }: Props & { kind: "parent" | "newer" | "banner" }) {
  const { data } = useQuery(readerQuery(context, id));
  const parent = kind === "parent";
  if (kind === "banner") return (
    <div className="reader-note reader-primary">
      <span>可能有更新版本　<strong>{data?.title}</strong>{data?.published_date && "（" + data.published_date + "）"}</span>
      <button className="reader-link" onClick={() => onOpen(id)}>查看新版</button>
    </div>
  );
  return (
    <div className="reader-related">
      <div className="reader-small">{parent ? "所属通知" : "可能的新版"}{data?.source_name && " · " + data.source_name}</div>
      <button className="reader-link" onClick={() => onOpen(id)}>
        {data?.title ?? (parent ? "查看所属通知" : "查看新版")}
      </button>
    </div>
  );
}

export default function ReaderRelations(props: Props & { parent?: string; newer: string[] }) {
  const { context, id, onOpen, parent, newer } = props;
  const attachments = useInfiniteQuery({
    queryKey: ["attachments", context.backend, context.snapshot_id, id],
    queryFn: ({ pageParam, signal }) => readAttachments(context, id, pageParam, signal),
    initialPageParam: 0,
    getNextPageParam: page => page.next_offset,
    staleTime: Infinity,
  });
  const items = attachments.data?.pages.flatMap(page => page.items) ?? [];
  return (
    <div className="reader-relations">
      {parent && <LinkedNotice {...props} id={parent} kind="parent" />}
      {items.map(file => (
        <div className="reader-related" key={file.document_id}>
          <button className="reader-link" onClick={() => onOpen(file.document_id)}>{file.title}</button>
          <div className="reader-small">{formatLabel(file.format)}</div>
        </div>
      ))}
      {attachments.isFetching && <LinearProgress aria-label="正在加载附件" />}
      {attachments.isError ? (
        <div className="reader-note reader-error" role="alert">
          {errorText(attachments.error)}
          <button className="reader-link" onClick={() => {
            if (attachments.isFetchNextPageError) void attachments.fetchNextPage();
            else void attachments.refetch();
          }}>重试</button>
        </div>
      ) : attachments.hasNextPage && (
        <Button disabled={attachments.isFetching} onClick={() => void attachments.fetchNextPage()}>更多附件</Button>
      )}
      {newer.map(key => <LinkedNotice {...props} key={key} id={key} kind="newer" />)}
      {attachments.isSuccess && !items.length && !parent && !newer.length && (
        <span role="status">当前没有可展示的附件或相关文档。</span>
      )}
    </div>
  );
}
