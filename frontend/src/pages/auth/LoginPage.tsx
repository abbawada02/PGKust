import { useState, type FormEvent } from "react";
import { useNavigate, Link, useLocation } from "react-router-dom";
import { isAxiosError } from "axios";
import { useAuth } from "../../context/AuthContext";
import Alert from "../../components/Alert";

export default function LoginPage() {
  const { login } = useAuth();
  const navigate = useNavigate();
  const location = useLocation();
  const message = (location.state as { message?: string } | null)?.message ?? "";
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(false);

  const handleSubmit = async (e: FormEvent) => {
    e.preventDefault();
    setError("");
    setLoading(true);
    try {
      const user = await login(email, password);
      if (user.role === "STUDENT") navigate("/student/dashboard");
      else if (user.role === "LECTURER") navigate("/lecturer/dashboard");
      else navigate("/admin/dashboard");
    } catch (err) {
      const detail = isAxiosError<{ detail?: string }>(err) ? err.response?.data?.detail : undefined;
      setError(detail || "Invalid email or password.");
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="auth-page min-vh-100 d-flex align-items-center">
      <div className="container">
        <div className="row justify-content-center">
          <div className="col-md-5">
            <div className="card auth-card shadow-lg border-0">
              <div className="card-body p-4 p-lg-5">
                <div className="text-center mb-4">
                  <img src="/campus-gate.svg" alt="ADUST campus logo" className="school-logo mb-3" />
                  <h3 className="fw-bold text-primary mb-1">ADUST</h3>
                  <p className="text-muted small mb-0">Computer Science Postgraduate Management System</p>
                </div>
                <Alert message={error} />
                <Alert type="success" message={message} />
                <form onSubmit={(e) => void handleSubmit(e)}>
                  <div className="mb-3">
                    <label className="form-label" htmlFor="email">Email Address</label>
                    <input id="email" type="email" className="form-control" required
                      value={email} onChange={(e) => setEmail(e.target.value)} />
                  </div>
                  <div className="mb-3">
                    <label className="form-label" htmlFor="password">Password</label>
                    <input id="password" type="password" className="form-control" required
                      value={password} onChange={(e) => setPassword(e.target.value)} />
                  </div>
                  <button className="btn btn-primary w-100" type="submit" disabled={loading}>
                    {loading ? "Signing in…" : "Sign In"}
                  </button>
                </form>
                <p className="text-end small mt-2 mb-0">
                  <Link to="/forgot-password">Forgot password?</Link>
                </p>
                <hr />
                <p className="text-center small mb-0">
                  <Link to="/register/student">Register as Student</Link>
                  {" · "}
                  <Link to="/register/lecturer">Register as Lecturer</Link>
                </p>
              </div>
            </div>
          </div>
        </div>
      </div>
    </div>
  );
}
