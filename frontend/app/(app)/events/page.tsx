"use client";

import { useState } from "react";
import { EVENT_KINDS, EventList } from "@/components/events";
import { Loading, Pager, Title } from "@/components/ui";
import { useApi } from "@/lib/api";
import type { AppEvent } from "@/lib/types";

export default function EventsPage() {
  const [kind, setKind] = useState("");
  const [page, setPage] = useState(1);
  const { data, meta, error } = useApi<AppEvent[]>(`/events?kind=${kind}&page=${page}`);
  return (
    <>
      <Title actions={
        <select aria-label="Loại hoạt động" className="input" value={kind} onChange={(e) => { setKind(e.target.value); setPage(1); }}>
          <option value="">Tất cả hoạt động</option>
          {Object.entries(EVENT_KINDS).map(([k, label]) => <option key={k} value={k}>{label}</option>)}
        </select>
      }>Nhật ký</Title>
      <div className="card">{data ? <EventList events={data} /> : <Loading error={error} />}</div>
      <Pager page={page} pages={meta.pages} onPage={setPage} />
    </>
  );
}
