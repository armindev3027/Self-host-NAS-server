import { Component, type ReactNode } from "react";
import { ManagementNotice } from "./ManagementLayout";

export class PageErrorBoundary extends Component<{ children: ReactNode; fa: boolean }, { failed: boolean }> {
  state = { failed: false };

  static getDerivedStateFromError() {
    return { failed: true };
  }

  render() {
    const { children, fa } = this.props;
    if (!this.state.failed) return children;
    return (
      <ManagementNotice
        tone="error"
        title={fa ? "صفحه باز نشد" : "Could not open this page"}
        action={<button type="button" className="btn" onClick={() => this.setState({ failed: false })}>
          {fa ? "تلاش دوباره" : "Try again"}
        </button>}
      />
    );
  }
}
