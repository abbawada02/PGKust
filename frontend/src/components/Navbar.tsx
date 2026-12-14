import { useEffect, useRef, useState } from "react";
import { Link, NavLink, useNavigate } from "react-router-dom";
import { useAuth } from "../context/AuthContext";
import { getNotifications, markAllRead, markRead } from "../api/notifications";
import { getApiErrorMessage } from "../api/errorMessage";
import type { Notification } from "../types";

const navigation = {
  STUDENT: [
    { to: "/student/dashboard", label: "Dashboard", icon: "bi-speedometer2" },
    { to: "/student/courses", label: "My Courses", icon: "bi-journal-bookmark" },
    { to: "/student/enroll", label: "Enroll", icon: "bi-plus-circle" },
    { to: "/student/materials", label: "Course Materials", icon: "bi-folder2-open" },
    { to: "/student/timetable", label: "Timetable", icon: "bi-calendar3" },
    { to: "/student/results", label: "Results and GPA", icon: "bi-clipboard-data" },
    { to: "/student/fees", label: "Fees", icon: "bi-cash-coin" },
    { to: "/student/apr", label: "Annual Progress", icon: "bi-file-earmark-text" },
  ],
  LECTURER: [
    { to: "/lecturer/dashboard", label: "Dashboard", icon: "bi-speedometer2" },
    { to: "/lecturer/allocations", label: "My Courses", icon: "bi-journal-bookmark" },
    { to: "/lecturer/timetable", label: "Timetable", icon: "bi-calendar3" },
    { to: "/lecturer/results/upload", label: "Upload Results", icon: "bi-cloud-upload" },
    { to: "/lecturer/apr", label: "Annual Progress", icon: "bi-file-earmark-text" },
  ],
  ADMIN: [
    { to: "/admin/dashboard", label: "Dashboard", icon: "bi-speedometer2" },
    { to: "/admin/fees", label: "Fee Review", icon: "bi-cash-coin" },
    { to: "/admin/students", label: "Pending Students", icon: "bi-people" },
    { to: "/admin/students/all", label: "All Students", icon: "bi-people-fill" },
    { to: "/admin/student-review", label: "Student Review", icon: "bi-person-lines-fill" },
    { to: "/admin/lecturers", label: "Pending Lecturers", icon: "bi-person-workspace" },
    { to: "/admin/lecturers/all", label: "All Lecturers", icon: "bi-person-vcard" },
    { to: "/admin/courses", label: "Course Allocation", icon: "bi-journal-bookmark" },
    { to: "/admin/academic", label: "Academic Setup", icon: "bi-mortarboard" },
    { to: "/admin/enrollments", label: "Enrollments", icon: "bi-card-checklist" },
    { to: "/admin/results", label: "Results", icon: "bi-clipboard-data" },
    { to: "/admin/timetable", label: "Timetable", icon: "bi-calendar3" },
    { to: "/admin/apr", label: "Annual Progress", icon: "bi-file-earmark-text" },
  ],
} as const;

export default function Navbar() {
  const { user, logout, loadUser } = useAuth();
  const navigate = useNavigate();
  const [unread, setUnread] = useState(0);
  const [notifications, setNotifications] = useState<Notification[]>([]);
  const [notificationError, setNotificationError] = useState("");
  const [showDropdown, setShowDropdown] = useState(false);
  const [sidebarOpen, setSidebarOpen] = useState(true);
  const dropdownRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    let active = true;
    if (user) {
      getNotifications()
        .then(({ data }) => {
          if (!active) return;
          setUnread(data.count);
          setNotifications(data.results);
          setNotificationError("");
        })
        .catch((err: unknown) => {
          if (active) setNotificationError(getApiErrorMessage(err, "Notifications could not be loaded."));
        });
    }
    return () => { active = false; };
  }, [user]);

  useEffect(() => {
    const onClickOutside = (event: MouseEvent) => {
      if (dropdownRef.current && !dropdownRef.current.contains(event.target as Node)) {
        setShowDropdown(false);
      }
    };
    document.addEventListener("mousedown", onClickOutside);
    return () => document.removeEventListener("mousedown", onClickOutside);
  }, []);

  const handleLogout = async () => {
    await logout();
    navigate("/login");
  };

  const handleOpenNotification = async (notification: Notification) => {
    if (!notification.is_read) {
      try {
        await markRead(notification.id);
        const { data } = await getNotifications();
        setUnread(data.count);
        setNotifications(data.results);
        setNotificationError("");
      } catch (err) {
        setNotificationError(getApiErrorMessage(err, "This notification could not be marked as read."));
      }
    }
    setShowDropdown(false);
    await loadUser();
    if (notification.link) navigate(notification.link);
  };

  const handleMarkAll = async () => {
    try {
      await markAllRead();
      const { data } = await getNotifications();
      setUnread(data.count);
      setNotifications(data.results);
      setNotificationError("");
    } catch (err) {
      setNotificationError(getApiErrorMessage(err, "Notifications could not be marked as read."));
    }
  };

  if (!user) return null;

  const initials = `${user.first_name?.[0] ?? ""}${user.last_name?.[0] ?? ""}`.toUpperCase();
  const navLinkClass = ({ isActive }: { isActive: boolean }) =>
    `nav-link${isActive ? " active" : ""}`;

  return (
    <>
      <div className="topbar-actions">
        <div className="position-relative" ref={dropdownRef}>
          <button
            type="button"
            className="btn btn-link text-white position-relative px-2 py-1 border-0 topbar-notification"
            aria-label="Notifications"
            aria-expanded={showDropdown}
            onClick={() => setShowDropdown((value) => !value)}
          >
            <i className="bi bi-bell-fill fs-5" />
            <span className="ms-2 notification-label">Notifications</span>
            {unread > 0 && (
              <span className="position-absolute top-0 start-100 translate-middle badge rounded-pill bg-danger">
                {unread}
              </span>
            )}
          </button>
          {showDropdown && (
            <div className="dropdown-menu show p-0 notification-panel">
              <div className="d-flex justify-content-between align-items-center px-3 py-2 border-bottom">
                <span className="fw-bold small">Notifications</span>
                <button type="button" className="btn btn-sm btn-link p-0" onClick={() => void handleMarkAll()}>
                  Mark all read
                </button>
              </div>
              {notificationError && (
                <div className="alert alert-danger small m-2 py-1">{notificationError}</div>
              )}
              {notifications.length === 0 ? (
                <div className="text-center text-muted small py-4">No notifications.</div>
              ) : (
                notifications.slice(0, 10).map((notification) => (
                  <button
                    key={notification.id}
                    type="button"
                    className={`dropdown-item py-2 border-bottom ${!notification.is_read ? "fw-semibold" : ""}`}
                    onClick={() => void handleOpenNotification(notification)}
                  >
                    <div className="small text-muted">[{notification.notification_type}]</div>
                    <div>{notification.title}</div>
                    <div className="small text-muted text-truncate">{notification.message}</div>
                    <div className="small text-muted">{new Date(notification.created_at).toLocaleString()}</div>
                  </button>
                ))
              )}
              <Link
                to="/notifications"
                className="d-block text-center small py-2 border-top"
                onClick={() => setShowDropdown(false)}
              >
                View all
              </Link>
            </div>
          )}
        </div>
      </div>

      <nav className={`navbar navbar-expand-lg navbar-dark app-sidebar ${sidebarOpen ? "is-open" : "is-collapsed"}`}>
        <div className="container d-flex flex-column px-3 h-100">
          <div className="d-flex align-items-center justify-content-between mb-2 gap-2 sidebar-header">
            <button
              type="button"
              className="sidebar-toggle d-none d-lg-inline-flex"
              aria-label={sidebarOpen ? "Collapse sidebar" : "Expand sidebar"}
              onClick={() => setSidebarOpen((value) => !value)}
            >
              <i className={`bi ${sidebarOpen ? "bi-chevron-double-left" : "bi-chevron-double-right"}`} />
            </button>
            {sidebarOpen && (
              <Link className="navbar-brand fw-bold d-flex align-items-center gap-2 py-2 mb-0 brand-text" to="/">
                <span className="brand-mark">CS</span>
                <span>ADUST CS PGMS</span>
              </Link>
            )}
            <button
              className="navbar-toggler"
              type="button"
              data-bs-toggle="collapse"
              data-bs-target="#navMain"
              aria-controls="navMain"
              aria-expanded="false"
              aria-label="Toggle navigation"
            >
              <span className="navbar-toggler-icon" />
            </button>
          </div>
          <div className="collapse navbar-collapse sidebar-body" id="navMain">
            <ul className="navbar-nav me-auto mb-2 mb-lg-0">
              {navigation[user.role].filter(({ to }) => {
                if (to === "/student/apr") {
                  return !!user.profile && "programme" in user.profile && user.profile.programme === "PHD";
                }
                if (to === "/admin/apr") {
                  return !!user.profile && "admin_role" in user.profile && user.profile.admin_role === "PG_COORDINATOR";
                }
                return true;
              }).map(({ to, label, icon }) => (
                <li className="nav-item" key={to}>
                  <NavLink className={navLinkClass} to={to}>
                    <i className={`bi ${icon} nav-icon`} />
                    <span className="nav-label">{label}</span>
                  </NavLink>
                </li>
              ))}
            </ul>
          </div>

          <div className="sidebar-footer mt-auto border-top border-light border-opacity-25 pt-3">
            <div className="sidebar-user">
              <span className="user-avatar">{initials || "?"}</span>
              <Link className="text-white small user-name" to="/profile">
                {user.first_name} {user.last_name}
              </Link>
            </div>
            <button className="btn btn-logout btn-sm w-100" onClick={() => void handleLogout()}>
              <i className="bi bi-box-arrow-right nav-icon" />
              <span className="nav-label">Logout</span>
            </button>
          </div>
        </div>
      </nav>
    </>
  );
}
