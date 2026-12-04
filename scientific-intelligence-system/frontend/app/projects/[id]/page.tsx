"use client";

import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import { type FormEvent, useEffect, useRef, useState } from "react";

import { ExperimentsPanel } from "@/components/ExperimentsPanel";
import { FlowPanel } from "@/components/FlowPanel";
import { LibraryPanel } from "@/components/LibraryPanel";
import { Failure } from "@/components/records";
import { SearchPanel } from "@/components/SearchPanel";
import { type ApiError, api } from "@/lib/api";
import type { Project } from "@/lib/types";

const TABS = [
  { id: "flow", label: "Collect literature" },
  { id: "library", label: "Library" },
  { id: "search", label: "Search the text" },
  { id: "experiments", label: "Datasets and predictions" },
] as const;
type TabId = (typeof TABS)[number]["id"];

function RenameProject({ project, onRename }: { project: Project; onRename: (value: Project) => void }) {
  const [name, setName] = useState(project.name);
  const [renaming, setRenaming] = useState(false);
  const [error, setError] = useState<ApiError | null>(null);
  const disclosure = useRef<HTMLDetailsElement>(null);
  const control = useRef<HTMLElement>(null);

  function close(name: string) {
    setName(name);
    setError(null);
    if (disclosure.current) disclosure.current.open = false;
    control.current?.focus();
  }

  async function save(event: FormEvent) {
    event.preventDefault();
    setRenaming(true);
    setError(null);
    try {
      const renamed = await api.patch<Project>(`/projects/${project.id}`, { name: name.trim() });
      onRename(renamed);
      close(renamed.name);
    } catch (caught) {
      setError(caught as ApiError);
    } finally {
      setRenaming(false);
    }
  }

  return (
    <details ref={disclosure} className="stack measure">
      <summary ref={control} className="linkish">Rename project</summary>
      <form onSubmit={save} className="stack">
        <div>
          <label htmlFor="rename-project">Project name</label>
          <input
            id="rename-project"
            type="text"
            value={name}
            onChange={(event) => setName(event.target.value)}
            maxLength={200}
            disabled={renaming}
            required
          />
        </div>
        {error && <Failure error={error} />}
        <div className="row">
          <button className="button" disabled={renaming || !name.trim() || name.trim() === project.name}>
            {renaming ? "Saving…" : "Save name"}
          </button>
          <button className="button quiet" type="button" disabled={renaming} onClick={() => close(project.name)}>
            Cancel
          </button>
        </div>
      </form>
    </details>
  );
}

export default function ProjectPage() {
  const { id } = useParams<{ id: string }>();
  const [project, setProject] = useState<Project | null>(null);
  const [error, setError] = useState<ApiError | null>(null);
  const [tab, setTab] = useState<TabId>("library");
  const [confirming, setConfirming] = useState(false);
  const [deleting, setDeleting] = useState(false);
  const router = useRouter();

  useEffect(() => {
    api.get<Project>(`/projects/${id}`).then(setProject, setError);
  }, [id]);

  async function remove() {
    setDeleting(true);
    try {
      await api.delete(`/projects/${id}`);
      router.push("/");
    } catch (caught) {
      setError(caught as ApiError);
      setDeleting(false);
    }
  }

  if (error) {
    return (
      <div className="stack measure">
        <Failure error={error} />
        <p>
          <Link href="/">Back to projects</Link>
        </p>
      </div>
    );
  }
  if (!project) return <p className="muted">Loading project…</p>;

  return (
    <div className="stack-lg">
      <div className="tight">
        <p className="small">
          <Link href="/">Projects</Link>
        </p>
        <h1>{project.name}</h1>
        {project.description && <p className="measure">{project.description}</p>}
        <RenameProject key={project.id} project={project} onRename={setProject} />
      </div>

      <div className="tabs" role="tablist" aria-label="Project sections">
        {TABS.map((item) => (
          <button
            key={item.id}
            type="button"
            role="tab"
            id={`tab-${item.id}`}
            aria-selected={tab === item.id}
            aria-controls="project-panel"
            onClick={() => setTab(item.id)}
          >
            {item.label}
          </button>
        ))}
      </div>

      <section id="project-panel" role="tabpanel" aria-labelledby={`tab-${tab}`}>
        {tab === "flow" && <FlowPanel projectId={id} />}
        {tab === "library" && <LibraryPanel projectId={id} />}
        {tab === "search" && <SearchPanel projectId={id} />}
        {tab === "experiments" && <ExperimentsPanel key={id} projectId={id} />}
      </section>

      <section className="stack measure" aria-label="Delete this project">
        {!confirming ? (
          <button type="button" className="linkish" onClick={() => setConfirming(true)}>
            Delete this project…
          </button>
        ) : (
          <div className="notice stop stack">
            <p>
              Delete “{project.name}”, its library list, datasets, stored predictions and
              recorded measurements? This cannot be undone. The works
              themselves and their stored text are shared with other projects and are kept.
            </p>
            <div className="row">
              <button type="button" className="button danger" disabled={deleting} onClick={remove}>
                {deleting ? "Deleting…" : "Delete project"}
              </button>
              <button type="button" className="button quiet" onClick={() => setConfirming(false)}>
                Keep it
              </button>
            </div>
          </div>
        )}
      </section>
    </div>
  );
}
