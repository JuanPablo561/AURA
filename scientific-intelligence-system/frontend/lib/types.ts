// Shapes of the API responses this interface reads. Hand-written subset of the
// backend contracts (packages/contracts/jsonschema); unknown extra fields are ignored.

export type PublicationType = "peer_reviewed" | "preprint" | "retracted" | "unknown";

export interface Project {
  id: string;
  name: string;
  description: string;
  owner_id: string;
  created_at: string;
}

export interface ScientificDocument {
  id: string;
  title: string;
  authors: string[];
  year: number | null;
  journal: string | null;
  doi: string | null;
  pmid: string | null;
  pmcid: string | null;
  source_connector: string;
  publication_type: PublicationType;
  license: string | null;
}

export interface LibraryEntry {
  project_id: string;
  document: ScientificDocument;
  added_by: string;
  added_at: string;
}

export interface Fragment {
  id: string;
  document_id: string;
  identifier: string;
  excerpt: string;
  location: string;
  retrieved_at: string | null;
  quality_notes: string[];
}

export interface FragmentPage {
  note: string;
  document_id: string;
  total: number;
  offset: number;
  fragments: Fragment[];
}

export interface IngestionReport {
  document_id: string;
  pmcid: string;
  licence: string;
  fragments: number;
  captions: number;
  flagged_fragments: number;
}

export interface SearchHit {
  rank: number;
  score: number;
  fragment: Fragment;
  document: ScientificDocument;
}

export interface SearchResponse {
  query: string;
  scope: string;
  documents_in_library: number;
  documents_with_full_text: number;
  fragments_searched: number;
  evidence_found: boolean;
  message: string;
  results: SearchHit[];
}

export type FullTextStatus =
  | "ingested"
  | "already_ingested"
  | "refused"
  | "failed"
  | "source_unavailable"
  | "not_attempted"
  | "not_from_this_run";

export interface FlowHit {
  rank: number;
  score: number;
  fragment: Fragment;
}

export interface FlowDocument {
  document: ScientificDocument;
  selected_in_this_run: boolean;
  newly_added: boolean;
  found_by: { source: string; rank: number }[];
  full_text: FullTextStatus;
  full_text_detail: string;
  fragments_stored: number;
  warnings: string[];
  hits: FlowHit[];
}

export interface FlowReport {
  question: string;
  scope: string;
  complete: boolean;
  sources: { source: string; status: "ok" | "unavailable"; returned: number; detail: string }[];
  candidates_found: number;
  candidates_not_selected: number;
  selection_not_found: string[];
  documents_selected: number;
  documents_with_full_text: number;
  evidence_found: boolean;
  message: string;
  documents: FlowDocument[];
  limitations: string[];
}

export interface Capability {
  component: string;
  status: string;
  phase: number;
  notes: string;
}

export interface Candidate {
  key: string;
  document: ScientificDocument;
  found_by: { source: string; rank: number }[];
  in_library: boolean;
  warnings: string[];
}

export interface CandidateList {
  question: string;
  scope: string;
  complete: boolean;
  sources: FlowReport["sources"];
  candidates: Candidate[];
}

export interface FlowTask {
  id: string;
  status: "queued" | "running" | "succeeded" | "failed" | "cancelled" | "timed_out";
  stage: string;
  done: number;
  total: number;
  cancel_requested: boolean;
  durability: string;
  error: string | null;
  report: FlowReport | null;
}
