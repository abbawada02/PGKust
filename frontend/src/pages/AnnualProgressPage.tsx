import { useState, type FormEvent } from "react";
import { isAxiosError } from "axios";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { approveAPR, createAPR, endorseAPR, getAPRs, submitAPR, updateAPR } from "../api/reports";
import type { APRDraft } from "../api/reports";
import Alert from "../components/Alert";
import LoadingSpinner from "../components/LoadingSpinner";
import { useAuth } from "../context/AuthContext";
import type { AnnualProgressReport, APRStatus } from "../types";

const STATUS_LABELS: Record<APRStatus, string> = {
  DRAFT: "Draft",
  SUBMITTED: "Awaiting supervisor",
  SUPERVISOR_ENDORSED: "Awaiting coordinator",
  COORDINATOR_APPROVED: "Approved",
  REJECTED: "Rejected",
};

const FIELDS = [
  ["research_progress", "Research progress"],
  ["training_activities", "Training activities"],
  ["publications", "Publications"],
  ["issues_concerns", "Issues and concerns"],
  ["next_year_plan", "Plan for next year"],
] as const;

const emptyDraft: APRDraft = {
  year_of_study: 1, research_progress: "", training_activities: "",
  publications: "", issues_concerns: "", next_year_plan: "",
};

const resubmissionReady = import.meta.env.VITE_APR_RESUBMISSION_READY === "true";

function message(error: unknown, fallback: string): string {
  if (!isAxiosError<Record<string, unknown>>(error)) return fallback;
  const data = error.response?.data;
  if (!data) return fallback;
  const errors = data.errors && typeof data.errors === "object" && !Array.isArray(data.errors)
    ? data.errors as Record<string, unknown> : data;
  if (typeof data.detail === "string") return data.detail;
  if (typeof errors.detail === "string") return errors.detail;
  const labels = [["year_of_study", "Year of study"], ...FIELDS] as const;
  const fieldErrors = labels.flatMap(([field, label]) => {
    const value = errors[field];
    return Array.isArray(value) && value.every((item) => typeof item === "string")
      ? [`${label}: ${value.join(" ")}`] : [];
  });
  return fieldErrors.join(" ") || fallback;
}

function DraftForm({ report, onClose }: { report?: AnnualProgressReport; onClose: () => void }) {
  const queryClient = useQueryClient();
  const [formError, setFormError] = useState("");
  const [form, setForm] = useState<APRDraft>(report ? {
    year_of_study: report.year_of_study,
    research_progress: report.research_progress,
    training_activities: report.training_activities,
    publications: report.publications,
    issues_concerns: report.issues_concerns,
    next_year_plan: report.next_year_plan,
  } : emptyDraft);
  const mutation = useMutation({
    mutationFn: (draft: APRDraft) => {
      if (!report) return createAPR(draft);
      const changes: Partial<APRDraft> = {};
      if (draft.year_of_study !== report.year_of_study) changes.year_of_study = draft.year_of_study;
      for (const [field] of FIELDS) {
        if (draft[field] !== report[field]) changes[field] = draft[field];
      }
      return updateAPR(report.id, changes);
    },
    onSuccess: async () => {
      await queryClient.invalidateQueries({ queryKey: ["annual-progress"] });
      onClose();
    },
  });

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setFormError("");
    if (report && form.year_of_study === report.year_of_study &&
      FIELDS.every(([field]) => form[field] === report[field])) {
      if (report.status === "REJECTED") {
        setFormError("Make at least one change before saving the rejected report.");
      } else {
        onClose();
      }
      return;
    }
    mutation.mutate(form);
  }

  return (
    <div className="card mb-4">
      <div className="card-body">
        <h5>{report?.status === "REJECTED" ? "Edit rejected report" : report ? "Edit draft" : "Create draft for the current session"}</h5>
        {formError && <Alert message={formError} />}
        {mutation.isError && <Alert message={message(mutation.error, "Could not save your draft. Please try again.")} />}
        <form onSubmit={submit}>
          <label className="form-label" htmlFor="apr-year">Year of study</label>
          <input id="apr-year" className="form-control mb-3" type="number" min={1} max={32767}
            required value={form.year_of_study}
            onChange={(event) => setForm({ ...form, year_of_study: Number(event.target.value) })} />
          {FIELDS.map(([field, label]) => (
            <div className="mb-3" key={field}>
              <label className="form-label" htmlFor={`apr-${field}`}>{label}</label>
              <textarea id={`apr-${field}`} className="form-control" rows={3}
                value={form[field]} onChange={(event) => setForm({ ...form, [field]: event.target.value })} />
            </div>
          ))}
          <div className="d-flex gap-2">
            <button type="submit" className="btn btn-primary" disabled={mutation.isPending}>
              {mutation.isPending ? "Saving…" : "Save draft"}
            </button>
            <button type="button" className="btn btn-outline-secondary" onClick={onClose} disabled={mutation.isPending}>Cancel</button>
          </div>
        </form>
      </div>
    </div>
  );
}

function ReportCard({ report, role, onEdit, editing }: {
  report: AnnualProgressReport;
  role: "STUDENT" | "LECTURER" | "ADMIN";
  onEdit: () => void;
  editing: boolean;
}) {
  const queryClient = useQueryClient();
  const [comments, setComments] = useState("");
  const mutation = useMutation({
    mutationFn: (action: "submit" | "endorse" | "approve" | "reject") => {
      if (action === "submit") return submitAPR(report.id);
      if (action === "endorse") return endorseAPR(report.id, comments.trim());
      return approveAPR(report.id, action, comments.trim());
    },
    onSuccess: async () => {
      setComments("");
      await queryClient.invalidateQueries({ queryKey: ["annual-progress"] });
    },
  });

  const canSubmit = role === "STUDENT" && report.status === "DRAFT";
  const canEditRejected = role === "STUDENT" && report.status === "REJECTED" && resubmissionReady;
  const canEndorse = role === "LECTURER" && report.status === "SUBMITTED";
  const canDecide = role === "ADMIN" && report.status === "SUPERVISOR_ENDORSED";
  return (
    <div className="card mb-3">
      <div className="card-body">
        <div className="d-flex justify-content-between flex-wrap gap-2 mb-2">
          <h5 className="mb-0">{role === "STUDENT" ? report.session_name : `${report.student_name} — ${report.session_name}`}</h5>
          <span className="badge bg-secondary">{STATUS_LABELS[report.status]}</span>
        </div>
        <div className="text-muted mb-3">Year of study: {report.year_of_study}</div>
        {FIELDS.map(([field, label]) => (
          <div className="mb-2" key={field}>
            <strong>{label}</strong>
            <div style={{ whiteSpace: "pre-wrap" }}>{report[field] || "—"}</div>
          </div>
        ))}
        {report.supervisor_comments && <p><strong>Supervisor comments:</strong> {report.supervisor_comments}</p>}
        {report.coordinator_comments && <p><strong>Coordinator comments:</strong> {report.coordinator_comments}</p>}
        {role === "STUDENT" && report.status === "REJECTED" && (
          <div className="alert alert-warning">{canEditRejected
            ? "Edit and save this report to return it to draft, then submit it again."
            : "Resubmission is not yet available. Contact your coordinator for guidance."}</div>
        )}
        {mutation.isError && <Alert message={message(mutation.error, "Could not update this report. Please try again.")} />}
        {(canEndorse || canDecide) && (
          <div className="mb-3">
            <label htmlFor={`comments-${report.id}`} className="form-label">Comments</label>
            <textarea id={`comments-${report.id}`} className="form-control" rows={3}
              value={comments} onChange={(event) => setComments(event.target.value)} />
          </div>
        )}
        <div className="d-flex gap-2 flex-wrap">
          {canEditRejected && <button className="btn btn-outline-primary" type="button" onClick={onEdit} disabled={mutation.isPending || editing}>Edit rejected report</button>}
          {canSubmit && <>
            <button className="btn btn-outline-primary" type="button" onClick={onEdit} disabled={mutation.isPending || editing}>Edit draft</button>
            <button className="btn btn-primary" type="button" onClick={() => mutation.mutate("submit")} disabled={mutation.isPending || editing}>Submit to supervisor</button>
          </>}
          {canEndorse && <button className="btn btn-primary" type="button" onClick={() => mutation.mutate("endorse")} disabled={mutation.isPending}>Endorse</button>}
          {canDecide && <>
            <button className="btn btn-success" type="button" onClick={() => mutation.mutate("approve")} disabled={mutation.isPending}>Approve</button>
            <button className="btn btn-outline-danger" type="button" onClick={() => mutation.mutate("reject")} disabled={mutation.isPending}>Reject</button>
          </>}
        </div>
      </div>
    </div>
  );
}

export default function AnnualProgressPage() {
  const { user } = useAuth();
  const [editing, setEditing] = useState<number | "new" | null>(null);
  const isPhd = user?.role === "STUDENT" && !!user.profile && "programme" in user.profile && user.profile.programme === "PHD";
  const isCoordinator = user?.role === "ADMIN" && !!user.profile && "admin_role" in user.profile && user.profile.admin_role === "PG_COORDINATOR";
  const allowed = isPhd || user?.role === "LECTURER" || isCoordinator;
  const reports = useQuery({
    queryKey: ["annual-progress", user?.id],
    queryFn: async () => (await getAPRs()).data,
    enabled: !!allowed,
  });

  if (!user || !allowed) return <div className="container py-4"><div className="alert alert-warning">Annual progress reports are available to PhD students, supervisors and the PG Coordinator.</div></div>;
  if (reports.isPending) return <LoadingSpinner />;
  if (reports.isError) return <div className="container py-4"><Alert message={message(reports.error, "Could not load reports. Please try again.")} /><button className="btn btn-outline-primary" onClick={() => void reports.refetch()}>Retry</button></div>;

  const visible = reports.data.filter((report) =>
    user.role === "STUDENT" || (user.role === "LECTURER" && report.status === "SUBMITTED") ||
    (user.role === "ADMIN" && report.status === "SUPERVISOR_ENDORSED"),
  );
  const selected = typeof editing === "number" ? reports.data.find((report) =>
    report.id === editing && (report.status === "DRAFT" || (resubmissionReady && report.status === "REJECTED"))) : undefined;

  return (
    <div className="container py-4" style={{ maxWidth: 900 }}>
      <h4 className="fw-bold text-white">Annual Progress Reports</h4>
      <p className="text-white">{user.role === "STUDENT" ? "Create and track your annual reports." : "Review reports awaiting your decision."}</p>
      {user.role === "STUDENT" && editing === null && (
        <button className="btn btn-primary mb-3" onClick={() => setEditing("new")}>Create draft</button>
      )}
      {user.role === "STUDENT" && (editing === "new" || selected) && (
        <DraftForm key={editing} report={selected} onClose={() => setEditing(null)} />
      )}
      {visible.length === 0 && <div className="alert alert-info">No reports to display.</div>}
      {visible.map((report) => (
        <ReportCard key={report.id} report={report} role={user.role} editing={editing !== null} onEdit={() => setEditing(report.id)} />
      ))}
    </div>
  );
}
