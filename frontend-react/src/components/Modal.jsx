export default function Modal({ open, onClose, children }) {
  if (!open) return null;
  return (
    <div
      className="modal-bg show"
      onClick={(e) => {
        if (e.target === e.currentTarget) onClose();
      }}
    >
      <div className="modal">{children}</div>
    </div>
  );
}
