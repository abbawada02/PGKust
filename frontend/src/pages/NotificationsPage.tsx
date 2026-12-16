import { useState, useEffect, useCallback } from "react";
import { useNavigate } from "react-router-dom";
import { useAuth } from "../context/AuthContext";
import { getNotifications, markRead, markAllRead } from "../api/notifications";
import { getApiErrorMessage } from "../api/errorMessage";
import LoadingSpinner from "../components/LoadingSpinner";
import type { Notification } from "../types";

export default function NotificationsPage() {
  const [notifications, setNotifications] = useState<Notification[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const navigate = useNavigate();
  const { loadUser } = useAuth();

  const load = useCallback(() => {
    setLoading(true);
    void getNotifications()
      .then(({ data }) => {
        setNotifications(data.results);
        setError("");
      })
      .catch((err: unknown) => setError(getApiErrorMessage(err, "Could not load notifications.")))
      .finally(() => setLoading(false));
  }, []);

  useEffect(() => { load(); }, [load]);

  const handleMarkRead = (pk: number) => void markRead(pk)
    .then(load)
    .catch((err: unknown) => setError(getApiErrorMessage(err, "Could not mark this notification as read.")));
  const handleMarkAll = () => void markAllRead()
    .then(load)
    .catch((err: unknown) => setError(getApiErrorMessage(err, "Could not mark notifications as read.")));

  const handleOpen = (n: Notification) => {
    if (!n.is_read) handleMarkRead(n.id);
    void loadUser();
    if (n.link) navigate(n.link);
  };

  if (loading) return <LoadingSpinner />;

  return (
    <div className="container py-4">
      <div className="d-flex justify-content-between align-items-center mb-3">
        <h5 className="fw-bold mb-0">Notifications</h5>
        <button className="btn btn-sm btn-outline-secondary" onClick={handleMarkAll}>
          Mark All Read
        </button>
      </div>
      {error && <div className="alert alert-danger" role="alert">{error}</div>}
      {!error && notifications.length === 0 && (
        <div className="text-center text-muted py-5">No notifications.</div>
      )}
      <div className="list-group">
        {notifications.map((n) => (
          <div
            key={n.id}
            role={n.link ? "button" : undefined}
            onClick={n.link ? () => handleOpen(n) : undefined}
            className={`list-group-item list-group-item-action d-flex justify-content-between align-items-start ${!n.is_read ? "list-group-item-light fw-semibold" : ""} ${n.link ? "cursor-pointer" : ""}`}
            style={n.link ? { cursor: "pointer" } : undefined}
          >
            <div>
              <small className="text-muted">[{n.notification_type}]</small>
              <div>{n.title}</div>
              <small className="text-muted">{n.message}</small>
              <div><small className="text-muted">{new Date(n.created_at).toLocaleString()}</small></div>
            </div>
            {!n.is_read && (
              <button
                className="btn btn-sm btn-outline-primary ms-3 flex-shrink-0"
                onClick={(e) => { e.stopPropagation(); handleMarkRead(n.id); }}
              >
                Mark read
              </button>
            )}
          </div>
        ))}
      </div>
    </div>
  );
}
