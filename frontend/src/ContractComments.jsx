import React, {useCallback, useEffect, useRef, useState} from "react";
import {Check, MessageCircle, RefreshCw, Send} from "lucide-react";
import {api, Busy, Dialog, formatDate} from "./common";
import "./contract-comments.css";

export function useContractComments(report, visible) {
  const path = "reports/" + report.id + "/comments";
  const request = useRef(null);
  const [state,setState] = useState(null);
  const [loadError,setLoadError] = useState("");

  const refresh = useCallback(async () => {
    request.current?.abort();
    const controller = new AbortController();
    request.current = controller;
    try {
      const result = await api(path,"GET",undefined,controller.signal);
      if (!controller.signal.aborted) {
        setState(result);
        setLoadError("");
      }
    } catch (error) {
      if (!controller.signal.aborted) {
        setState(null);
        setLoadError(error.message);
      }
    }
  },[path]);

  useEffect(()=>{
    if (!visible) return;
    refresh();
    const update = ()=>{if (!document.hidden) refresh();};
    const timer = setInterval(update,15000);
    window.addEventListener("focus",update);
    return ()=>{
      request.current?.abort();
      clearInterval(timer);
      window.removeEventListener("focus",update);
    };
  },[visible,refresh,report.assignee_id,report.decision,report.next_id]);

  const replace = useCallback(result=>{
    request.current?.abort();
    setState(result);
    setLoadError("");
  },[]);
  const threads = new Map(state?.threads.map(thread=>[thread.line,thread]));
  return {path,state,threads,loadError,refresh,replace};
}

export function ParagraphCommentButton({number, thread, open}) {
  const Icon = thread?.resolved ? Check : MessageCircle;
  const label = thread ? "Открыть обсуждение абзаца " + number : "Обсудить абзац " + number;
  return <button type="button" className={"paragraph-comment" + (thread ? " has-thread" : "")}
    onClick={open} aria-label={label} aria-haspopup="dialog" title={label}>
    <Icon size={16} aria-hidden="true"/>
    {thread && <span aria-hidden="true">{thread.posts.length}</span>}
  </button>;
}

export default function ContractComments({data, line, excerpt, close}) {
  const {path,state,threads,loadError,refresh,replace} = data;
  const [text,setText] = useState("");
  const [working,setWorking] = useState("");
  const [error,setError] = useState("");
  const [notice,setNotice] = useState("");
  const thread = threads.get(line);
  const canReply = !!state?.can_write && !thread?.resolved;

  async function send(event) {
    event.preventDefault();
    if (working || !canReply || !text.trim()) return;
    setWorking("post");
    setError("");
    setNotice("");
    try {
      const anchor = thread ? {thread_id:thread.id} : {line};
      replace(await api(path,"POST",{...anchor,text}));
      setText("");
      setNotice("Комментарий отправлен.");
    } catch (e) {
      setError(e.message);
      if ([401,403,404,409].includes(e.status)) await refresh();
    } finally {setWorking("");}
  }
  async function toggleResolution() {
    if (working || !thread?.can_resolve) return;
    setWorking("resolve");
    setError("");
    setNotice("");
    try {
      replace(await api(path+"/"+thread.id,"PATCH",{resolved:!thread.resolved,revision:thread.revision}));
      setNotice(thread.resolved ? "Обсуждение открыто." : "Обсуждение закрыто.");
    } catch (e) {
      setError(e.message);
      if ([401,403,404,409].includes(e.status)) await refresh();
    } finally {setWorking("");}
  }

  return <Dialog title="Обсуждение абзаца" busy={!!working} onClose={close}>
    <form onSubmit={send}>
      <div className="modal-body contract-comments">
        <blockquote className="contract-comment-excerpt">{excerpt}</blockquote>
        {!state ? loadError ? <p className="message error" role="alert">{loadError}</p> :
          <Busy>Загружаем обсуждение…</Busy> : <>
          {thread?.resolved && <span className="contract-comments-status"><Check size={16}/>Обсуждение закрыто</span>}
          {!!thread?.posts.length && <ol className="contract-comment-messages" aria-label="Комментарии">
            {thread.posts.map(post=><li key={post.id}>
              <div><strong>{post.name}</strong><time dateTime={post.created_at}>{formatDate(post.created_at)}</time></div>
              <p>{post.text}</p>
            </li>)}
          </ol>}
          {canReply && <label className="label">
            {thread ? "Ответ" : "Комментарий"}
            <textarea required rows={3} maxLength={2000} value={text} disabled={!!working}
              onChange={event=>{setText(event.target.value);setError("");}}/>
          </label>}
          {state.limit_reached ? <p className="subtle">Достигнут предел комментариев этой версии.</p> :
            !state.can_write && <p className="subtle">Комментарии доступны для чтения.</p>}
        </>}
        {error && <p className="message error" role="alert">{error}</p>}
        <span className="contract-comment-announcement" role="status">{notice}</span>
      </div>
      <div className="dialog-foot flex between wrap contract-comments-actions">
        <button type="button" className="text-button" onClick={refresh} disabled={!!working}>
          <RefreshCw size={16}/>Обновить</button>
        <div className="flex wrap">
          {thread?.can_resolve && <button type="button" className="btn" onClick={toggleResolution} disabled={!!working}>
            {thread.resolved ? "Открыть обсуждение" : "Закрыть обсуждение"}
          </button>}
          {canReply && <button type="submit" className="btn primary" disabled={!text.trim() || !!working}>
            {working==="post" ? <Busy>Отправляем…</Busy> : <><Send size={16}/>Отправить</>}
          </button>}
        </div>
      </div>
    </form>
  </Dialog>;
}
