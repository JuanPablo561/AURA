"use client";

import Link from "next/link";
import { type FormEvent, useEffect, useState } from "react";

import { Failure } from "@/components/records";
import { type ApiError, api } from "@/lib/api";
import type { Project } from "@/lib/types";

export default function ProjectsPage() {
  const [projects, setProjects] = useState<Project[] | null>(null);
  const [error, setError] = useState<ApiError | null>(null);
  const [name, setName] = useState("");
  const [description, setDescription] = useState("");
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    api.get<Project[]>("/projects").then(setProjects, setError);
  }, []);

  async function create(event: FormEvent) {
    event.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const project = await api.post<Project>("/projects", { name, description });
      setProjects((current) => [...(current ?? []), project]);
      setName("");
      setDescription("");
    } catch (caught) {
      setError(caught as ApiError);
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="stack-lg">
      <h1>Projects</h1>

      {projects === null && !error && <p className="muted">Loading projects…</p>}
      {projects?.length === 0 && (
        <p className="measure">
          You have no projects yet. A project holds one library of works and the text ingested from
          them; nothing in it is visible from other projects.
        </p>
      )}
      {projects && projects.length > 0 && (
        <ul className="list">
          {projects.map((project) => (
            <li key={project.id} className="tight">
              <Link href={`/projects/${project.id}`} className="record-title">
                {project.name}
              </Link>
              {project.description && <p className="measure">{project.description}</p>}
              <p className="small muted">
                Created {new Date(project.created_at).toLocaleDateString()}
              </p>
            </li>
          ))}
        </ul>
      )}

      <form onSubmit={create} className="stack measure">
        <h2>Create a project</h2>
        <div>
          <label htmlFor="project-name">Name</label>
          <input
            id="project-name"
            type="text"
            maxLength={200}
            value={name}
            onChange={(event) => setName(event.target.value)}
            required
          />
        </div>
        <div>
          <label htmlFor="project-description">What it is about (optional)</label>
          <textarea
            id="project-description"
            maxLength={5000}
            value={description}
            onChange={(event) => setDescription(event.target.value)}
          />
        </div>
        {error && <Failure error={error} />}
        <button className="button" disabled={busy || !name.trim()}>
          {busy ? "Creating…" : "Create project"}
        </button>
      </form>
    </div>
  );
}
