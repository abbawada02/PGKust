import { useCallback, useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { getAllLecturers, updateLecturer } from "../../api/auth";
import { getApiErrorMessage } from "../../api/errorMessage";
import LoadingSpinner from "../../components/LoadingSpinner";
import Alert from "../../components/Alert";
import type { LecturerProfile } from "../../types";

interface EditForm {
  first_name: string;
  last_name: string;
  staff_id: string;
  specialization: string;
  is_supervisor: boolean;
}

export default function AdminAllLecturersPage() {
  const [lecturers, setLecturers] = useState<LecturerProfile[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [statusFilter, setStatusFilter] = useState("");
  const [search, setSearch] = useState("");
  const [editingId, setEditingId] = useState<number | null>(null);
  const [editForm, setEditForm] = useState<EditForm | null>(null);
  const [saving, setSaving] = useState(false);

  const fetchLecturers = useCallback(async () => {
    const { data } = await getAllLecturers(statusFilter || undefined, search);
    return data;
  }, [search, statusFilter]);

  useEffect(() => {
    let active = true;
    fetchLecturers()
      .then((data) => {
        if (active) setLecturers(data);
      })
      .catch((err: unknown) => {
        if (active) setError(getApiErrorMessage(err, "Could not load lecturers. Please try again."));
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => { active = false; };
  }, [fetchLecturers]);

  const startEdit = (lecturer: LecturerProfile) => {
    setEditingId(lecturer.id);
    setEditForm({
      first_name: lecturer.first_name,
      last_name: lecturer.last_name,
      staff_id: lecturer.staff_id,
      specialization: lecturer.specialization,
      is_supervisor: lecturer.is_supervisor,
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
      const { data } = await updateLecturer(pk, editForm);
      setLecturers((current) => current.map((lecturer) => lecturer.id === pk ? data : lecturer));
      cancelEdit();
    } catch (err) {
      setError(getApiErrorMessage(err, "Could not save changes. Check the fields and try again."));
    } finally {
      setSaving(false);
    }
  };

  if (loading) return <LoadingSpinner />;

  return (
    <div className="container py-4">
      <div className="d-flex justify-content-between align-items-center mb-3">
        <div>
          <h4 className="fw-bold mb-1 text-white">All Lecturers</h4>
          <p className="text-white mb-0">Search and edit lecturers across all account statuses.</p>
        </div>
        <Link to="/admin/lecturers" className="btn btn-outline-light btn-sm">Pending Approvals</Link>
      </div>
      <Alert message={error} />

      <div className="row g-2 mb-3">
        <div className="col-md-5">
          <label className="visually-hidden" htmlFor="lecturer-search">Search lecturers</label>
          <input
            id="lecturer-search"
            className="form-control form-control-sm"
            placeholder="Search name, email or staff ID"
            value={search}
            onChange={(event) => setSearch(event.target.value)}
          />
        </div>
        <div className="col-md-3">
          <label className="visually-hidden" htmlFor="lecturer-status">Filter by status</label>
          <select
            id="lecturer-status"
            className="form-select form-select-sm"
            value={statusFilter}
            onChange={(event) => setStatusFilter(event.target.value)}
          >
            <option value="">All Statuses</option>
            <option value="PENDING">Pending</option>
            <option value="ACTIVE">Active</option>
          </select>
        </div>
      </div>

      {lecturers.length === 0 ? (
        <div className="card border-0 shadow-sm">
          <div className="card-body text-center text-muted py-5">No lecturers found.</div>
        </div>
      ) : (
        <div className="card border-0 shadow-sm">
          <div className="table-responsive">
            <table className="table table-hover align-middle mb-0">
              <thead className="table-light">
                <tr>
                  <th>Name</th>
                  <th>Email</th>
                  <th>Staff ID</th>
                  <th>Specialization</th>
                  <th>Supervisor</th>
                  <th>Status</th>
                  <th className="text-end">Actions</th>
                </tr>
              </thead>
              <tbody>
                {lecturers.map((lecturer) => {
                  const isEditing = editingId === lecturer.id;
                  return (
                    <tr key={lecturer.id}>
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
                          <td>{lecturer.email}</td>
                          <td>
                            <input
                              aria-label="Staff ID"
                              className="form-control form-control-sm"
                              value={editForm.staff_id}
                              onChange={(event) => setEditForm({ ...editForm, staff_id: event.target.value })}
                            />
                          </td>
                          <td>
                            <input
                              aria-label="Specialization"
                              className="form-control form-control-sm"
                              value={editForm.specialization}
                              onChange={(event) => setEditForm({ ...editForm, specialization: event.target.value })}
                            />
                          </td>
                          <td>
                            <input
                              aria-label="Available as supervisor"
                              type="checkbox"
                              checked={editForm.is_supervisor}
                              onChange={(event) => setEditForm({
                                ...editForm,
                                is_supervisor: event.target.checked,
                              })}
                            />
                          </td>
                          <td>{lecturer.status}</td>
                          <td className="text-end">
                            <button
                              className="btn btn-sm btn-primary me-2"
                              disabled={saving}
                              onClick={() => void saveEdit(lecturer.id)}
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
                          <td>{lecturer.full_name}</td>
                          <td>{lecturer.email}</td>
                          <td>{lecturer.staff_id}</td>
                          <td>{lecturer.specialization}</td>
                          <td>{lecturer.is_supervisor ? "Yes" : "No"}</td>
                          <td>
                            <span className={`badge ${lecturer.status === "ACTIVE"
                              ? "bg-success"
                              : "bg-secondary"}`}>
                              {lecturer.status}
                            </span>
                          </td>
                          <td className="text-end">
                            <button
                              className="btn btn-sm btn-outline-secondary"
                              onClick={() => startEdit(lecturer)}
                            >
                              Edit
                            </button>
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
