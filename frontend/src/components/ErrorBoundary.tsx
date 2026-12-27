import { Component, ErrorInfo, ReactNode } from "react";
import { Button } from "@/components/ui/button";

interface Props {
  children: ReactNode;
}

interface State {
  hasError: boolean;
  message: string;
}

export class ErrorBoundary extends Component<Props, State> {
  state: State = { hasError: false, message: "" };

  static getDerivedStateFromError(error: Error): State {
    return {
      hasError: true,
      message: error?.message || "An unexpected rendering error occurred.",
    };
  }

  componentDidCatch(error: Error, info: ErrorInfo) {
    console.error("Veridict ErrorBoundary caught:", error, info.componentStack);
  }

  render() {
    if (this.state.hasError) {
      return (
        <div className="flex min-h-screen items-center justify-center bg-background px-6 text-foreground">
          <div className="surface-sheet max-w-md space-y-4 p-8 text-center">
            <div className="micro-label">Unexpected error</div>
            <h1 className="font-display text-[32px] leading-tight">
              This view could not render.
            </h1>
            <p className="text-[13.5px] text-muted-foreground">{this.state.message}</p>
            <div className="flex justify-center gap-2 pt-2">
              <Button
                size="sm"
                onClick={() => {
                  this.setState({ hasError: false, message: "" });
                  window.location.hash = "#/investigations";
                }}
              >
                Return to workspace
              </Button>
              <Button
                variant="outline"
                size="sm"
                onClick={() => window.location.reload()}
              >
                Reload page
              </Button>
            </div>
          </div>
        </div>
      );
    }
    return this.props.children;
  }
}
