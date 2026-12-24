import { useState, useEffect, useCallback } from "react";
import { Link } from "react-router-dom";
import { isAxiosError } from "axios";
import { getAvailableAllocations, getMyEnrollments, enroll } from "../../api/courses";
import { getApiErrorMessage } from "../../api/errorMessage";
import LoadingSpinner from "../../components/LoadingSpinner";
import Alert from "../../components/Alert";
import { useAuth } from "../../context/AuthContext";
import type { AvailableAllocation, Enrollment } from "../../types";

export default function StudentEnrollPage() {
  const { user } = useAuth();
  const isPhd = user?.role === "STUDENT" && !!user.profile &&
    "programme" in user.profile && user.profile.programme === "PHD";
  const [allocations, setAllocations] = useState<AvailableAllocation[]>([]);
  const [enrollments, setEnrollments] = useState<Enrollment[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [success, setSuccess] = useState("");
  const [enrollmentError, setEnrollmentError] = useState<{ message: string; refused: boolean } | null>(null);
  const [enrollingId, setEnrollingId] = useState<number | null>(null);

  const fetchCourses = useCallback(async () => {
    const [allocationsResponse, enrollmentsResponse] = await Promise.all([
      getAvailableAllocations(),
      getMyEnrollments(),
    ]);
    return { allocations: allocationsResponse.data, enrollments: enrollmentsResponse.data };
  }, []);

  useEffect(() => {
    let active = true;
    fetchCourses()
      .then((data) => {
        if (active) {
          setAllocations(data.allocations);
          setEnrollments(data.enrollments);
        }
      })
      .catch((err: unknown) => {
        if (active) setError(getApiErrorMessage(err, "Failed to load available courses."));
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => { active = false; };
  }, [fetchCourses]);

  const handleEnroll = async (allocationId: number) => {
    setEnrollingId(allocationId);
    setError("");
    setSuccess("");
    setEnrollmentError(null);
    try {
      const { data: enrollment } = await enroll(allocationId);
      setEnrollments((current) => [
        ...current.filter((item) => item.allocation !== allocationId),
        enrollment,
      ]);
      setAllocations((current) => current.map((item) =>
        item.id === allocationId ? { ...item, already_enrolled: true } : item));
      setSuccess("Enrollment request submitted. Await admin approval.");
      try {
        const data = await fetchCourses();
        setAllocations(data.allocations);
        setEnrollments(data.enrollments);
      } catch {
        setError("Your request was submitted, but the course list could not be refreshed. Reload the page.");
      }
    } catch (err: unknown) {
      const response = isAxiosError<{ detail?: string; errors?: { detail?: string } }>(err) ? err.response : undefined;
      const detail = response?.data?.detail ?? response?.data?.errors?.detail;
      setEnrollmentError({
        message: typeof detail === "string" ? detail : "Enrollment failed. Please try again.",
        refused: response?.status === 400 || response?.status === 403,
      });
    } finally {
      setEnrollingId(null);
    }
  };

  if (loading) return <LoadingSpinner />;

  return (
    <div className="container py-4">
      <div className="d-flex justify-content-between align-items-center mb-3">
        <div>
          <h4 className="fw-bold mb-0 text-white">Enroll in Courses</h4>
          <p className="text-white small mb-0">Available course allocations for the current session</p>
        </div>
        <Link to="/student/courses" className="btn btn-outline-secondary btn-sm text-white">My Courses →</Link>
      </div>
      <Alert type="danger" message={error} />
      <Alert type="success" message={success} />
      {enrollmentError && (
        <div className="alert alert-danger" role="alert">
          <div>{enrollmentError.message}</div>
          {enrollmentError.refused && (
            <div className="mt-2">
              <Link className="alert-link" to="/student/fees">Check fees</Link>
              {isPhd && <>
                {" · "}<Link className="alert-link" to="/student/apr">View annual progress</Link>
                {" · "}For APR clearance, contact your supervisor.
              </>}
            </div>
          )}
        </div>
      )}

      {allocations.length === 0 ? (
        <div className="alert alert-info">No course allocations are available for enrollment right now.</div>
      ) : (
        <div className="card border-0 shadow-sm">
          <div className="table-responsive">
            <table className="table table-hover align-middle mb-0">
              <thead className="table-light">
                <tr>
                  <th>Code</th>
                  <th>Title</th>
                  <th>Lecturer</th>
                  <th>Semester</th>
                  <th>Credit Units</th>
                  <th className="text-end">Action</th>
                </tr>
              </thead>
              <tbody>
                {allocations.map((a) => {
                  const rejected = enrollments.some(
                    (enrollment) => enrollment.allocation === a.id && enrollment.status === "REJECTED",
                  );
                  return (
                    <tr key={a.id}>
                      <td><code>{a.course_code}</code></td>
                      <td>{a.course_title}</td>
                      <td>{a.lecturer_name}</td>
                      <td>{a.semester}</td>
                      <td>{a.credit_units}</td>
                      <td className="text-end">
                        <button
                          className="btn btn-sm btn-primary"
                          disabled={(a.already_enrolled && !rejected) || enrollingId !== null}
                          onClick={() => void handleEnroll(a.id)}
                        >
                          {enrollingId === a.id ? "…" : rejected ? "Re-enroll" : a.already_enrolled ? "Enrolled" : "Enroll"}
                        </button>
                      </td>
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
