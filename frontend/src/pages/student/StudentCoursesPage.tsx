import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { isAxiosError } from "axios";
import { dropEnrollment, getMaterials, getMyEnrollments } from "../../api/courses";
import LoadingSpinner from "../../components/LoadingSpinner";
import type { CourseMaterial, Enrollment } from "../../types";

function StatusBadge({ status }: { status: Enrollment["status"] }) {
  const map = {
    APPROVED: "success",
    PENDING: "warning",
    REJECTED: "danger",
  } as const;
  return <span className={`badge bg-${map[status]}`}>{status}</span>;
}

function fileIcon(filename: string) {
  const extension = filename.split(".").pop()?.toLowerCase();
  if (extension === "pdf") return "📄";
  if (["ppt", "pptx"].includes(extension ?? "")) return "📊";
  if (["doc", "docx"].includes(extension ?? "")) return "📝";
  if (["xls", "xlsx"].includes(extension ?? "")) return "📈";
  if (["zip", "rar"].includes(extension ?? "")) return "🗜️";
  return "📎";
}

function CourseMaterialsRow({ allocationId }: { allocationId: number }) {
  const [materials, setMaterials] = useState<CourseMaterial[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");

  useEffect(() => {
    let active = true;
    getMaterials(allocationId)
      .then(({ data }) => {
        if (active) setMaterials(data);
      })
      .catch((err: unknown) => {
        const detail = isAxiosError<{ detail?: string }>(err)
          ? err.response?.data?.detail
          : undefined;
        if (active) setError(detail ?? "Failed to load materials.");
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => { active = false; };
  }, [allocationId]);

  if (loading) {
    return <div className="p-3 text-muted small">Loading materials…</div>;
  }
  if (error) return <div className="p-3 text-danger small">{error}</div>;
  if (materials.length === 0) {
    return <div className="p-3 text-muted small">No materials uploaded by the lecturer yet.</div>;
  }

  return (
    <ul className="list-group list-group-flush">
      {materials.map((material) => (
        <li
          key={material.id}
          className="list-group-item d-flex justify-content-between align-items-center py-2 ps-4"
        >
          <div>
            <span className="me-2">{fileIcon(material.file)}</span>
            <span>{material.title}</span>
            {material.description && (
              <div className="text-muted small ms-4" style={{ whiteSpace: "pre-wrap" }}>
                {material.description}
              </div>
            )}
            <span className="text-muted small ms-2">
              {new Date(material.uploaded_at).toLocaleDateString("en-GB", {
                day: "numeric",
                month: "short",
                year: "numeric",
              })}
            </span>
          </div>
          {material.file_available ? (
            <a
              href={material.file}
              target="_blank"
              rel="noopener noreferrer"
              className="btn btn-sm btn-outline-primary"
            >
              Download
            </a>
          ) : (
            <span className="text-danger small">File unavailable</span>
          )}
        </li>
      ))}
    </ul>
  );
}

export default function StudentCoursesPage() {
  const [enrollments, setEnrollments] = useState<Enrollment[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [expandedId, setExpandedId] = useState<number | null>(null);
  const [droppingId, setDroppingId] = useState<number | null>(null);
  const [actionMessage, setActionMessage] = useState<{ type: "success" | "error"; text: string } | null>(null);

  useEffect(() => {
    let active = true;
    getMyEnrollments()
      .then(({ data }) => {
        if (active) setEnrollments(data);
      })
      .catch(() => {
        if (active) setError("Failed to load your courses. Please try again.");
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => { active = false; };
  }, []);

  const handleDrop = async (enrollment: Enrollment) => {
    if (!window.confirm(`Drop ${enrollment.course_code} — ${enrollment.course_title}?`)) return;
    setDroppingId(enrollment.id);
    setActionMessage(null);
    try {
      await dropEnrollment(enrollment.id);
      setEnrollments((current) => current.filter((item) => item.id !== enrollment.id));
      setActionMessage({ type: "success", text: `${enrollment.course_code} enrollment dropped.` });
      if (expandedId === enrollment.allocation) setExpandedId(null);
    } catch (err: unknown) {
      const detail = isAxiosError<{ detail?: string }>(err)
        ? err.response?.data?.detail
        : undefined;
      setActionMessage({
        type: "error",
        text: detail ?? "Could not drop this enrollment. Please try again.",
      });
    } finally {
      setDroppingId(null);
    }
  };

  if (loading) return <LoadingSpinner />;

  const approved = enrollments.filter((enrollment) => enrollment.status === "APPROVED");
  const others = enrollments.filter((enrollment) => enrollment.status !== "APPROVED");

  return (
    <div className="container py-4">
      <div className="d-flex justify-content-between align-items-center mb-4">
        <div>
          <h4 className="fw-bold mb-0 text-white">My Courses</h4>
          <p className="text-white small mb-0">
            {approved.length} approved &middot; {others.length} pending / rejected
          </p>
        </div>
        <Link to="/student/dashboard" className="btn btn-outline-light btn-sm">← Dashboard</Link>
      </div>

      {error && <div className="alert alert-danger">{error}</div>}
      {actionMessage && (
        <div className={`alert alert-${actionMessage.type === "success" ? "success" : "danger"}`}>
          {actionMessage.text}
        </div>
      )}
      {!error && enrollments.length === 0 ? (
        <div className="alert alert-info">
          You are not enrolled in any courses yet. Browse the available courses to request enrollment.
          <Link className="alert-link ms-1" to="/student/enroll">Enroll now</Link>
        </div>
      ) : (
        <>
          {approved.length > 0 && (
            <div className="card border-0 shadow-sm mb-4">
              <div className="card-header bg-white fw-semibold">
                Enrolled Courses <span className="badge bg-success ms-2">{approved.length}</span>
              </div>
              <div className="list-group list-group-flush">
                {approved.map((enrollment) => (
                  <div key={enrollment.id}>
                    <div className="list-group-item d-flex justify-content-between align-items-start gap-3">
                      <div>
                        <span className="fw-semibold me-2"><code>{enrollment.course_code}</code></span>
                        {enrollment.course_title}
                        <div className="text-muted small mt-1">
                          {enrollment.credit_units} CU &middot; Lecturer: {enrollment.lecturer_name}
                        </div>
                      </div>
                      <div className="d-flex align-items-center gap-2 flex-wrap justify-content-end">
                        <StatusBadge status={enrollment.status} />
                        <button
                          type="button"
                          className="btn btn-sm btn-outline-secondary"
                          aria-expanded={expandedId === enrollment.allocation}
                          onClick={() => setExpandedId((current) =>
                            current === enrollment.allocation ? null : enrollment.allocation)}
                        >
                          {expandedId === enrollment.allocation ? "Hide Materials" : "Materials"}
                        </button>
                        <Link
                          to={`/student/materials/${enrollment.allocation}`}
                          className="btn btn-sm btn-outline-primary"
                        >
                          Open Materials
                        </Link>
                        <button
                          type="button"
                          className="btn btn-sm btn-outline-danger"
                          disabled={droppingId === enrollment.id}
                          onClick={() => void handleDrop(enrollment)}
                        >
                          {droppingId === enrollment.id ? "Dropping…" : "Drop"}
                        </button>
                      </div>
                    </div>
                    {expandedId === enrollment.allocation && (
                      <CourseMaterialsRow allocationId={enrollment.allocation} />
                    )}
                  </div>
                ))}
              </div>
            </div>
          )}

          {others.length > 0 && (
            <div className="card border-0 shadow-sm">
              <div className="card-header bg-white fw-semibold text-muted">
                Pending / Rejected Enrollments
              </div>
              <div className="table-responsive">
                <table className="table table-sm mb-0">
                  <thead className="table-light">
                    <tr>
                      <th>Code</th>
                      <th>Title</th>
                      <th>Credit Units</th>
                      <th>Lecturer</th>
                      <th>Status</th>
                    </tr>
                  </thead>
                  <tbody>
                    {others.map((enrollment) => (
                      <tr key={enrollment.id}>
                        <td><code>{enrollment.course_code}</code></td>
                        <td>{enrollment.course_title}</td>
                        <td>{enrollment.credit_units}</td>
                        <td>{enrollment.lecturer_name}</td>
                        <td><StatusBadge status={enrollment.status} /></td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          )}
        </>
      )}
    </div>
  );
}
