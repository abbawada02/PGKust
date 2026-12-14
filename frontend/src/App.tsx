import { lazy, Suspense } from "react";
import { BrowserRouter, Routes, Route, Navigate, useLocation } from "react-router-dom";
import { AuthProvider, useAuth } from "./context/AuthContext";
import Navbar from "./components/Navbar";
import ProtectedRoute from "./components/ProtectedRoute";
import LoadingSpinner from "./components/LoadingSpinner";

const LoginPage = lazy(() => import("./pages/auth/LoginPage"));
const ForgotPasswordPage = lazy(() => import("./pages/auth/ForgotPasswordPage"));
const ResetPasswordPage = lazy(() => import("./pages/auth/ResetPasswordPage"));
const ProfilePage = lazy(() => import("./pages/ProfilePage"));
const StudentRegisterPage = lazy(() => import("./pages/auth/StudentRegisterPage"));
const LecturerRegisterPage = lazy(() => import("./pages/auth/LecturerRegisterPage"));
const StudentDashboard = lazy(() => import("./pages/student/StudentDashboard"));
const LecturerDashboard = lazy(() => import("./pages/lecturer/LecturerDashboard"));
const AdminDashboard = lazy(() => import("./pages/admin/AdminDashboard"));
const AdminFeesPage = lazy(() => import("./pages/admin/AdminFeesPage"));
const AdminStudentsPage = lazy(() => import("./pages/admin/AdminStudentsPage"));
const AdminLecturersPage = lazy(() => import("./pages/admin/AdminLecturersPage"));
const AdminAllStudentsPage = lazy(() => import("./pages/admin/AdminAllStudentsPage"));
const AdminAllLecturersPage = lazy(() => import("./pages/admin/AdminAllLecturersPage"));
const AdminCourseAllocationPage = lazy(() => import("./pages/admin/AdminCourseAllocationPage"));
const AdminEnrollmentsPage = lazy(() => import("./pages/admin/AdminEnrollmentsPage"));
const AdminResultsPage = lazy(() => import("./pages/admin/AdminResultsPage"));
const NotificationsPage = lazy(() => import("./pages/NotificationsPage"));
const LecturerMaterialsPage = lazy(() => import("./pages/lecturer/LecturerMaterialsPage"));
const StudentCoursesPage = lazy(() => import("./pages/student/StudentCoursesPage"));
const StudentEnrollPage = lazy(() => import("./pages/student/StudentEnrollPage"));
const LecturerResultsUploadPage = lazy(() => import("./pages/lecturer/LecturerResultsUploadPage"));
const StudentResultsPage = lazy(() => import("./pages/student/StudentResultsPage"));
const LecturerAllocationsPage = lazy(() => import("./pages/lecturer/LecturerAllocationsPage"));
const StudentTimetablePage = lazy(() => import("./pages/student/StudentTimetablePage"));
const StudentMaterialsPage = lazy(() => import("./pages/student/StudentMaterialsPage"));
const StudentCourseMaterialsPage = lazy(() => import("./pages/student/StudentCourseMaterialsPage"));
const StudentFeesPage = lazy(() => import("./pages/student/StudentFeesPage"));
const LecturerTimetablePage = lazy(() => import("./pages/lecturer/LecturerTimetablePage"));
const AdminTimetablePage = lazy(() => import("./pages/admin/AdminTimetablePage"));
const AdminAcademicPage = lazy(() => import("./pages/admin/AdminAcademicPage"));
const AdminStudentReviewPage = lazy(() => import("./pages/admin/AdminStudentReviewPage"));
const AnnualProgressPage = lazy(() => import("./pages/AnnualProgressPage"));

function RoleRedirect() {
  const { user, loading } = useAuth();
  if (loading) return null;
  if (!user) return <Navigate to="/login" replace />;
  if (user.role === "STUDENT")  return <Navigate to="/student/dashboard" replace />;
  if (user.role === "LECTURER") return <Navigate to="/lecturer/dashboard" replace />;
  return <Navigate to="/admin/dashboard" replace />;
}

export default function App() {
  return (
    <AuthProvider>
      <BrowserRouter>
        <AppRoutes />
      </BrowserRouter>
    </AuthProvider>
  );
}

function AppRoutes() {
  const { pathname } = useLocation();
  const isAuthPage = ["/login", "/register/student", "/register/lecturer"].includes(pathname);

  return (
    <div className={`app-shell${isAuthPage ? " auth-shell" : ""}`}>
      {!isAuthPage && <Navbar />}
      <main className={`app-main${isAuthPage ? " auth-main" : ""}`}>
        <Suspense fallback={<LoadingSpinner />}>
          <Routes>
            {/* Public */}
            <Route path="/"                    element={<RoleRedirect />} />
            <Route path="/login"               element={<LoginPage />} />
            <Route path="/forgot-password"     element={<ForgotPasswordPage />} />
            <Route path="/reset-password/:uid/:token" element={<ResetPasswordPage />} />
            <Route path="/register/student"    element={<StudentRegisterPage />} />
            <Route path="/register/lecturer"   element={<LecturerRegisterPage />} />
            <Route path="/unauthorized"        element={<div className="text-center p-5"><h3>403 — Access Denied</h3></div>} />

            {/* All authenticated users */}
            <Route element={<ProtectedRoute />}>
              <Route path="/notifications" element={<NotificationsPage />} />
              <Route path="/profile" element={<ProfilePage />} />
            </Route>

            {/* Student */}
            <Route element={<ProtectedRoute allowedRoles={["STUDENT"]} />}>
              <Route path="/student/dashboard" element={<StudentDashboard />} />
              <Route path="/student/courses" element={<StudentCoursesPage />} />
              <Route path="/student/enroll" element={<StudentEnrollPage />} />
              <Route path="/student/results" element={<StudentResultsPage />} />
              <Route path="/student/gpa" element={<StudentResultsPage />} />
              <Route path="/student/timetable" element={<StudentTimetablePage />} />
              <Route path="/student/materials" element={<StudentMaterialsPage />} />
              <Route path="/student/materials/:allocationId" element={<StudentCourseMaterialsPage />} />
              <Route path="/student/fees" element={<StudentFeesPage />} />
              <Route path="/student/apr" element={<AnnualProgressPage />} />
            </Route>

            {/* Lecturer */}
            <Route element={<ProtectedRoute allowedRoles={["LECTURER"]} />}>
              <Route path="/lecturer/dashboard" element={<LecturerDashboard />} />
              <Route path="/lecturer/allocations" element={<LecturerAllocationsPage />} />
              <Route path="/lecturer/materials/:allocationId" element={<LecturerMaterialsPage />} />
              <Route path="/lecturer/results/upload" element={<LecturerResultsUploadPage />} />
              <Route path="/lecturer/timetable" element={<LecturerTimetablePage />} />
              <Route path="/lecturer/apr" element={<AnnualProgressPage />} />
            </Route>

            {/* Admin */}
            <Route element={<ProtectedRoute allowedRoles={["ADMIN"]} />}>
              <Route path="/admin/dashboard" element={<AdminDashboard />} />
              <Route path="/admin/fees" element={<AdminFeesPage />} />
              <Route path="/admin/students" element={<AdminStudentsPage />} />
              <Route path="/admin/student-review" element={<AdminStudentReviewPage />} />
              <Route path="/admin/students/all" element={<AdminAllStudentsPage />} />
              <Route path="/admin/lecturers" element={<AdminLecturersPage />} />
              <Route path="/admin/lecturers/all" element={<AdminAllLecturersPage />} />
              <Route path="/admin/courses" element={<AdminCourseAllocationPage />} />
              <Route path="/admin/academic" element={<AdminAcademicPage />} />
              <Route path="/admin/enrollments" element={<AdminEnrollmentsPage />} />
              <Route path="/admin/results" element={<AdminResultsPage />} />
              <Route path="/admin/timetable" element={<AdminTimetablePage />} />
              <Route path="/admin/apr" element={<AnnualProgressPage />} />
            </Route>

            <Route path="*" element={<Navigate to="/" replace />} />
          </Routes>
        </Suspense>
      </main>
    </div>
  );
}
