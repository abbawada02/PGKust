import { Link } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import api from "../../api/client";
import { getAdminDashboardStats } from "../../api/auth";
import LoadingSpinner from "../../components/LoadingSpinner";

const useCount = (key: string, url: string) =>
  useQuery({
    queryKey: ["admin-dashboard", key],
    queryFn: async () => (await api.get<unknown[]>(url)).data.length,
  });

export default function AdminDashboard() {
  const overview = useQuery({
    queryKey: ["admin-dashboard", "overview"],
    queryFn: async () => (await getAdminDashboardStats()).data,
  });
  const pendingStudents = useCount("pendingStudents", "/accounts/admin/students/pending/");
  const pendingLecturers = useCount("pendingLecturers", "/accounts/admin/lecturers/pending/");
  const batches = useCount("batches", "/results/batches/?status=PENDING");
  const fees = useCount("fees", "/fees/admin/list/?status=PENDING");
  const aprs = useCount("aprs", "/reports/apr/?status=SUBMITTED");

  const queries = [overview, pendingStudents, pendingLecturers, batches, fees, aprs];
  if (queries.some((query) => query.isPending)) return <LoadingSpinner />;

  const overviewCards = [
    { label: "Total Students", count: overview.data?.total_students, color: "primary" },
    { label: "Total Lecturers", count: overview.data?.total_lecturers, color: "info" },
    { label: "Total Courses", count: overview.data?.total_courses, color: "success" },
    { label: "Total Enrollments", count: overview.data?.total_enrollments, color: "secondary" },
  ];
  const approvalCards = [
    { label: "Pending Students", count: pendingStudents.data, to: "/admin/students", color: "warning" },
    { label: "Pending Lecturers", count: pendingLecturers.data, to: "/admin/lecturers", color: "info" },
    {
      label: "Pending Enrollments",
      count: overview.data?.pending_enrollments,
      to: "/admin/enrollments",
      color: "warning",
    },
    { label: "Result Batches", count: batches.data, to: "/admin/results", color: "primary" },
    { label: "Fee Approvals", count: fees.data, to: "/admin/fees", color: "danger" },
    { label: "APR Reviews", count: aprs.data, color: "secondary" },
  ];
  const hasError = queries.some((query) => query.isError);

  return (
    <div className="container dashboard-shell py-4 text-start">
      <div className="dashboard-header">
        <h4 className="fw-bold mb-1 text-white">Admin Dashboard</h4>
        <p className="text-white">Institution overview and pending approvals</p>
      </div>
      {hasError && (
        <div className="alert alert-danger" role="alert">
          Some dashboard totals could not be loaded. Refresh the page or check the affected service.
        </div>
      )}

      <div className="card border-0 shadow-sm quick-actions mb-4">
        <div className="card-header bg-white fw-bold">Quick Actions</div>
        <div className="card-body d-flex flex-wrap gap-2">
          <Link to="/admin/students" className="btn btn-outline-warning btn-sm">Review Students</Link>
          <Link to="/admin/results" className="btn btn-outline-primary btn-sm">Approve Results</Link>
          <Link to="/admin/courses" className="btn btn-outline-info btn-sm">Manage Courses</Link>
          <Link to="/admin/enrollments" className="btn btn-outline-warning btn-sm">Pending Enrollments</Link>
        </div>
      </div>

      <h6 className="text-uppercase text-white small fw-bold mb-2">System Overview</h6>
      <div className="row g-3 mb-4">
        {overviewCards.map(({ label, count, color }) => (
          <div key={label} className="col-6 col-lg-3">
            <div className={`card border-0 shadow-sm border-start border-4 border-${color} h-100 stat-card`}>
              <div className="card-body">
                <p className="text-muted small mb-1">{label}</p>
                <span className={`fs-3 fw-bold text-${color}`}>{count ?? "—"}</span>
              </div>
            </div>
          </div>
        ))}
      </div>

      <h6 className="text-uppercase text-white small fw-bold mb-2">Pending Approvals</h6>
      <div className="row g-3 mb-4">
        {approvalCards.map(({ label, count, to, color }) => {
          const card = (
            <div className={`card border-0 shadow-sm border-start border-4 border-${color} h-100 stat-card`}>
              <div className="card-body">
                <p className="text-muted small mb-1">{label}</p>
                <span className={`fs-3 fw-bold text-${color}`}>{count ?? "—"}</span>
              </div>
            </div>
          );
          return (
            <div key={label} className="col-6 col-md-4 col-lg-2">
              {to ? <Link to={to} className="text-decoration-none">{card}</Link> : card}
            </div>
          );
        })}
      </div>
    </div>
  );
}
