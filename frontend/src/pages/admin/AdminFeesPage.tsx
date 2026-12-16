import { useState } from "react";
import { isAxiosError } from "axios";
import { useQuery } from "@tanstack/react-query";
import { adminApproveFee, adminFeeList, getFeeReceipt } from "../../api/fees";
import Alert from "../../components/Alert";
import LoadingSpinner from "../../components/LoadingSpinner";
import type { FeePayment, PaymentStatus } from "../../types";

type FeeStatusFilter = "ALL" | PaymentStatus;

const STATUS_BADGE: Record<PaymentStatus, string> = {
  PENDING: "bg-warning text-dark",
  APPROVED: "bg-success",
  REJECTED: "bg-danger",
};

function getApiErrorMessage(error: unknown, fallback: string) {
  if (isAxiosError<{ detail?: string }>(error)) {
    return error.response?.data?.detail || fallback;
  }
  return fallback;
}

export default function AdminFeesPage() {
  const [statusFilter, setStatusFilter] = useState<FeeStatusFilter>("PENDING");
  const [actionError, setActionError] = useState("");
  const [actingId, setActingId] = useState<number | null>(null);
  const [viewingReceiptId, setViewingReceiptId] = useState<number | null>(null);
  const [rejectingId, setRejectingId] = useState<number | null>(null);
  const [rejectionReason, setRejectionReason] = useState("");

  const feesQuery = useQuery({
    queryKey: ["admin-fees", statusFilter],
    queryFn: async () => {
      const { data } = await adminFeeList(
        statusFilter === "ALL" ? undefined : { status: statusFilter },
      );
      return data;
    },
  });

  const handleApprove = async (feeId: number) => {
    setActingId(feeId);
    setActionError("");
    try {
      await adminApproveFee(feeId, "approve");
      await feesQuery.refetch();
    } catch (err) {
      setActionError(getApiErrorMessage(err, "Could not approve this payment."));
    } finally {
      setActingId(null);
    }
  };

  const handleReject = async (feeId: number) => {
    const reason = rejectionReason.trim();
    if (!reason) {
      setActionError("Enter a reason before rejecting this payment.");
      return;
    }

    setActingId(feeId);
    setActionError("");
    try {
      await adminApproveFee(feeId, "reject", reason);
      setRejectingId(null);
      setRejectionReason("");
      await feesQuery.refetch();
    } catch (err) {
      setActionError(getApiErrorMessage(err, "Could not reject this payment."));
    } finally {
      setActingId(null);
    }
  };

  const handleViewReceipt = async (feeId: number) => {
    setActionError("");
    const viewer = window.open("", "_blank");
    if (!viewer) {
      setActionError("Allow pop-ups to view the receipt.");
      return;
    }
    viewer.opener = null;
    setViewingReceiptId(feeId);
    try {
      const { data } = await getFeeReceipt(feeId);
      if (!["application/pdf", "image/jpeg", "image/png"].includes(data.type.toLowerCase())) {
        throw new Error("Unsupported receipt format.");
      }
      const url = URL.createObjectURL(data);
      viewer.location.href = url;
      window.setTimeout(() => URL.revokeObjectURL(url), 60000);
    } catch {
      viewer.close();
      setActionError("Could not open this receipt. Please check the file and try again.");
    } finally {
      setViewingReceiptId(null);
    }
  };

  const formatAmount = (amount: string) =>
    new Intl.NumberFormat("en-NG", { style: "currency", currency: "NGN" }).format(Number(amount));

  return (
    <div className="container py-4">
      <h4 className="fw-bold mb-1 text-white">Fee Review</h4>
      <p className="text-white">Review submitted fee payments and record approval decisions.</p>
    <Alert message={actionError || (
      feesQuery.isError ? getApiErrorMessage(feesQuery.error, "Could not load fee payments.") : ""
    )} />

      <div className="d-flex justify-content-between align-items-center gap-3 mb-3">
        <label className="text-white" htmlFor="fee-status-filter">Filter by status</label>
        <select
          id="fee-status-filter"
          className="form-select"
          style={{ maxWidth: 220 }}
          value={statusFilter}
          onChange={(event) => setStatusFilter(event.target.value as FeeStatusFilter)}
        >
          <option value="PENDING">Pending</option>
          <option value="APPROVED">Approved</option>
          <option value="REJECTED">Rejected</option>
          <option value="ALL">All statuses</option>
        </select>
      </div>

      {feesQuery.isPending ? (
        <LoadingSpinner />
      ) : (feesQuery.data ?? []).length === 0 ? (
        <div className="card border-0 shadow-sm">
          <div className="card-body text-center text-muted py-5">
            No fee payments match this status.
          </div>
        </div>
      ) : (
        <div className="card border-0 shadow-sm">
          <div className="table-responsive">
            <table className="table table-hover align-middle mb-0">
              <thead className="table-light">
                <tr>
                  <th>Student</th>
                  <th>Academic Session</th>
                  <th>Amount</th>
                  <th>Payment Method</th>
                  <th>Status</th>
                  <th className="text-end">Actions</th>
                </tr>
              </thead>
              <tbody>
                {(feesQuery.data ?? []).map((fee: FeePayment) => (
                  <tr key={fee.id}>
                    <td>{fee.student_name || "—"}</td>
                    <td>{fee.academic_year}</td>
                    <td>{formatAmount(fee.amount)}</td>
                    <td>{fee.payment_method === "MANUAL" ? "Manual bank payment" : "Online payment"}</td>
                    <td>
                      <span className={`badge ${STATUS_BADGE[fee.status]}`}>{fee.status}</span>
                    </td>
                    <td className="text-end">
                      {fee.receipt_file && (
                        <button
                          type="button"
                          className="btn btn-sm btn-outline-primary mb-2"
                          disabled={viewingReceiptId !== null}
                          onClick={() => void handleViewReceipt(fee.id)}
                        >
                          {viewingReceiptId === fee.id ? "Opening…" : "View receipt"}
                        </button>
                      )}
                      {fee.status === "PENDING" && (
                        rejectingId === fee.id ? (
                          <div className="d-flex flex-column align-items-end gap-2">
                            <textarea
                              className="form-control form-control-sm"
                              aria-label={`Rejection reason for ${fee.student_name}`}
                              placeholder="Reason for rejection"
                              rows={2}
                              value={rejectionReason}
                              onChange={(event) => setRejectionReason(event.target.value)}
                            />
                            <div className="d-flex gap-2">
                              <button
                                className="btn btn-sm btn-outline-secondary"
                                disabled={actingId === fee.id}
                                onClick={() => {
                                  setRejectingId(null);
                                  setRejectionReason("");
                                  setActionError("");
                                }}
                              >
                                Cancel
                              </button>
                              <button
                                className="btn btn-sm btn-danger"
                                disabled={actingId === fee.id}
                                onClick={() => void handleReject(fee.id)}
                              >
                                {actingId === fee.id ? "Rejecting…" : "Confirm reject"}
                              </button>
                            </div>
                          </div>
                        ) : (
                          <div className="d-flex justify-content-end gap-2">
                            <button
                              className="btn btn-sm btn-success"
                              disabled={actingId !== null}
                              onClick={() => void handleApprove(fee.id)}
                            >
                              {actingId === fee.id ? "Approving…" : "Approve"}
                            </button>
                            <button
                              className="btn btn-sm btn-outline-danger"
                              disabled={actingId !== null}
                              onClick={() => {
                                setRejectingId(fee.id);
                                setRejectionReason("");
                                setActionError("");
                              }}
                            >
                              Reject
                            </button>
                          </div>
                        )
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}
    </div>
  );
}
