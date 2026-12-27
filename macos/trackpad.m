// Tk's Aqua backend has no magnify binding. Observe only this application's events.
#import <AppKit/AppKit.h>

typedef int (*PlotInput)(double, double, double, double, double, int);

void *AblateWatchZoom(PlotInput plot) {
    NSEventMask mask = NSEventMaskMagnify | NSEventMaskSmartMagnify | NSEventMaskScrollWheel;
    id monitor = [NSEvent addLocalMonitorForEventsMatchingMask:mask handler:^NSEvent *(NSEvent *event) {
        NSWindow *window = event.window;
        if (!window || window != NSApp.keyWindow) return event;
        double dx = 0, dy = 0, zoom = 0;
        BOOL smart = event.type == NSEventTypeSmartMagnify;
        if (event.type == NSEventTypeScrollWheel) {
            if (!event.hasPreciseScrollingDeltas) return event;
            // Keep the OS scroll direction, but stop zooming on finger lift.
            if (event.momentumPhase == NSEventPhaseNone) {
                dx = event.scrollingDeltaX;
                dy = event.scrollingDeltaY;
            }
        } else if (!smart) {
            zoom = event.magnification;
        }
        NSPoint point = [window convertPointToScreen:event.locationInWindow];
        double y = NSMaxY(NSScreen.screens.firstObject.frame) - point.y;
        return plot(point.x, y, dx, dy, zoom, smart) ? nil : event;
    }];
    return (__bridge_retained void *)monitor;
}

void AblateStopZoom(void *token) {
    if (token) [NSEvent removeMonitor:(__bridge_transfer id)token];
}
