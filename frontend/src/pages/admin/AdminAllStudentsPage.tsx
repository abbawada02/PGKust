import { useCallback, useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { getApiErrorMessage } from "../../api/errorMessage";
import {
  changeStudentStatus,
  getAllLecturers,
  getAllStudents,
  updateStudent,
} from "../../api/auth";
import LoadingSpinner from "../../components/LoadingSpinner";
import Alert from "../../components/Alert";
import type { LecturerProfile, StudentProfile, ProgrammeType } from "../../types";

interface EditForm {
  first_name: string;
  last_name: string;
  matric_number: string;
  programme: ProgrammeType;
  admission_year: number;
  supervisor: number | null;
}

type StudentStatusAction = "reactivate" | "graduate" | "suspend";

export default function AdminAllStudentsPage() {
  const [students, setStudents] = useState<StudentProfile[]>([]);
  const [supervisors, setSupervisors] = useState<LecturerProfile[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [statusFilter, setStatusFilter] = useState("");
  const [search, setSearch] = useState("");
  const [editingId, setEditingId] = useState<number | null>(null);
  const [editForm, setEditForm] = useState<EditForm | null>(null);
  const [saving, setSaving] = useState(false);
  const [actingId, setActingId] = useState<number | null>(null);

  const fetchStudents = useCallback(async () => {
    const [studentsResponse, lecturersResponse] = await Promise.all([
      getAllStudents(statusFilter || undefined, search),
      getAllLecturers("ACTIVE"),
    ]);
    return {
      students: studentsResponse.data,
      supervisors: lecturersResponse.data.filter((lecturer) => lecturer.is_supervisor),
    };
  }, [search, statusFilter]);

  useEffect(() => {
    let active = true;
    fetchStudents()
      .then(({ students, supervisors }) => {
        if (!active) return;
        setStudents(students);
        setSupervisors(supervisors);
      })
      .catch((err: unknown) => {
        if (active) setError(getApiErrorMessage(err, "Could not load students or supervisors. Please try again."));
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => { active = false; };
  }, [fetchStudents]);

  const startEdit = (student: StudentProfile) => {
    setEditingId(student.id);
    setEditForm({
      first_name: student.first_name,
      last_name: student.last_name,
      matric_number: student.matric_number,
      programme: student.programme,
      admission_year: student.admission_year,
      supervisor: student.supervisor,
    });
    setError("");
  };

  const cancelEdit = () => {
    setEditingId(null);
    setEditForm(null);
  };

  const saveEdit = async (pk: number) => {
    if (!editForm) return;
    setSaving(true);
    setError("");
    try {
      const { data } = await updateStudent(pk, editForm);
      setStudents((current) => current.map((student) => student.id === pk ? data : student));
      cancelEdit();
    } catch (err) {
      setError(getApiErrorMessage(err, "Could not save changes. Check the fields and try again."));
    } finally {
      setSaving(false);
    }
  };

  const handleStatusChange = async (student: StudentProfile, action: StudentStatusAction) => {
    const confirmations: Record<StudentStatusAction, string> = {
      graduate: `Mark ${student.full_name} as graduated? They will lose access to the portal.`,
      suspend: `Suspend ${student.full_name}? They will lose access to the portal.`,
      reactivate: `Reactivate ${student.full_name}?`,
    };
    if (!window.confirm(confirmations[action])) return;

    setActingId(student.id);
    setError("");
    try {
      const { data } = await changeStudentStatus(student.id, action);
      setStudents((current) => {
        const updated = current.map((item) => item.id === student.id ? data : item);
        return statusFilter ? updated.filter((item) => item.status === statusFilter) : updated;
      });
    } catch (err) {
      setError(getApiErrorMessage(err, "Could not change the student's status. Please try again."));
    } finally {
      setActingId(null);
    }
  };

  if (loading) return <LoadingSpinner />;

  return (
    <div className="container py-4">
      <div className="d-flex justify-content-between align-items-center mb-3">
        <div>
          <h4 className="fw-bold mb-1 text-white">All Students</h4>
          <p className="text-white mb-0">Search, edit, assign supervisors, and manage student status.</p>
        </div>
        <Link to="/admin/students" className="btn btn-outline-light btn-sm">Pending Approvals</Link>
      </div>
      <Alert message={error} />

      <div className="row g-2 mb-3">
        <div className="col-md-5">
          <label className="visually-hidden" htmlFor="student-search">Search students</label>
          <input
            id="student-search"
            className="form-control form-control-sm"
            placeholder="Search name, email or matric number"
            value={search}
            onChange={(event) => setSearch(event.target.value)}
          />
        </div>
        <div className="col-md-3">
          <label className="visually-hidden" htmlFor="student-status">Filter by status</label>
          <select
            id="student-status"
            className="form-select form-select-sm"
            value={statusFilter}
            onChange={(event) => setStatusFilter(event.target.value)}
          >
            <option value="">All Statuses</option>
            <option value="PENDING">Pending</option>
            <option value="ACTIVE">Active</option>
            <option value="SUSPENDED">Suspended</option>
            <option value="GRADUATED">Graduated</option>
          </select>
        </div>
      </div>

      {students.length === 0 ? (
        <div className="card border-0 shadow-sm">
          <div className="card-body text-center text-muted py-5">No students found.</div>
        </div>
      ) : (
        <div className="card border-0 shadow-sm">
          <div className="table-responsive">
            <table className="table table-hover align-middle mb-0">
              <thead className="table-light">
                <tr>
                  <th>Name</th>
                  <th>Email</th>
                  <th>Matric No.</th>
                  <th>Programme</th>
                  <th>Supervisor</th>
                  <th>Admission Year</th>
                  <th>Status</th>
                  <th className="text-end">Actions</th>
                </tr>
              </thead>
              <tbody>
                {students.map((student) => {
                  const isEditing = editingId === student.id;
                  return (
                    <tr key={student.id}>
                      {isEditing && editForm ? (
                        <>
                          <td className="d-flex gap-1">
                            <input
                              aria-label="First name"
                              className="form-control form-control-sm"
                              value={editForm.first_name}
                              onChange={(event) => setEditForm({ ...editForm, first_name: event.target.value })}
                            />
                            <input
                              aria-label="Last name"
                              className="form-control form-control-sm"
                              value={editForm.last_name}
                              onChange={(event) => setEditForm({ ...editForm, last_name: event.target.value })}
                            />
                          </td>
                          <td>{student.email}</td>
                          <td>
                            <input
                              aria-label="Matric number"
                              className="form-control form-control-sm"
                              value={editForm.matric_number}
                              onChange={(event) => setEditForm({ ...editForm, matric_number: event.target.value })}
                            />
                          </td>
                          <td>
                            <select
                              aria-label="Programme"
                              className="form-select form-select-sm"
                              value={editForm.programme}
                              onChange={(event) => setEditForm({
                                ...editForm,
                                programme: event.target.value as ProgrammeType,
                              })}
                            >
                              <option value="MSC">MSc</option>
                              <option value="PHD">PhD</option>
                            </select>
                          </td>
                          <td>
                            <select
                              aria-label="Supervisor"
                              className="form-select form-select-sm"
                              value={editForm.supervisor ?? ""}
                              onChange={(event) => setEditForm({
                                ...editForm,
                                supervisor: event.target.value ? Number(event.target.value) : null,
                              })}
                            >
                              <option value="">Unassigned</option>
                              {editForm.supervisor !== null
                                && !supervisors.some((lecturer) => lecturer.id === editForm.supervisor) && (
                                  <option value={editForm.supervisor}>
                                    {student.supervisor_name || "Current supervisor"} (unavailable)
                                  </option>
                                )}
                              {supervisors.map((lecturer) => (
                                <option key={lecturer.id} value={lecturer.id}>
                                  {lecturer.full_name} ({lecturer.staff_id})
                                </option>
                              ))}
                            </select>
                          </td>
                          <td>
                            <input
                              aria-label="Admission year"
                              type="number"
                              className="form-control form-control-sm"
                              value={editForm.admission_year}
                              onChange={(event) => setEditForm({
                                ...editForm,
                                admission_year: Number(event.target.value),
                              })}
                            />
                          </td>
                          <td>{student.status}</td>
                          <td className="text-end">
                            <button
                              className="btn btn-sm btn-primary me-2"
                              disabled={saving}
                              onClick={() => void saveEdit(student.id)}
                            >
                              {saving ? "…" : "Save"}
                            </button>
                            <button
                              className="btn btn-sm btn-outline-secondary"
                              disabled={saving}
                              onClick={cancelEdit}
                            >
                              Cancel
                            </button>
                          </td>
                        </>
                      ) : (
                        <>
                          <td>{student.full_name}</td>
                          <td>{student.email}</td>
                          <td>{student.matric_number}</td>
                          <td>{student.programme}</td>
                          <td>{student.supervisor_name || "—"}</td>
                          <td>{student.admission_year}</td>
                          <td>
                            <span className={`badge ${student.status === "ACTIVE"
                              ? "bg-success"
                              : student.status === "SUSPENDED"
                                ? "bg-danger"
                                : "bg-secondary"}`}>
                              {student.status}
                            </span>
                          </td>
                          <td className="text-end">
                            <button
                              className="btn btn-sm btn-outline-secondary me-2"
                              onClick={() => startEdit(student)}
                            >
                              Edit
                            </button>
                            {student.status === "ACTIVE" && (
                              <>
                                <button
                                  className="btn btn-sm btn-outline-primary me-2"
                                  disabled={actingId === student.id}
                                  onClick={() => void handleStatusChange(student, "graduate")}
                                >
                                  Graduate
                                </button>
                                <button
                                  className="btn btn-sm btn-outline-danger"
                                  disabled={actingId === student.id}
                                  onClick={() => void handleStatusChange(student, "suspend")}
                                >
                                  Suspend
                                </button>
                              </>
                            )}
                            {(student.status === "SUSPENDED" || student.status === "GRADUATED") && (
                              <button
                                className="btn btn-sm btn-success"
                                disabled={actingId === student.id}
                                onClick={() => void handleStatusChange(student, "reactivate")}
                              >
                                Reactivate
                              </button>
                            )}
                          </td>
                        </>
                      )}
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        </div>
      )}
    </div>
  );
}
