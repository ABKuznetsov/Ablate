// Dispatch directly to the test process. No system input or accessibility permissions.
#import <AppKit/AppKit.h>

@interface TestMagnify : NSEvent
@property NSPoint point;
@property CGFloat delta;
@property BOOL scroll;
@property BOOL inertia;
@property NSPoint pixels;
@end

@implementation TestMagnify
- (NSEventType)type { return self.scroll ? NSEventTypeScrollWheel : NSEventTypeMagnify; }
- (NSWindow *)window { return NSApp.keyWindow; }
- (NSInteger)windowNumber { return self.window.windowNumber; }
- (NSPoint)locationInWindow { return self.point; }
- (CGFloat)magnification { return self.delta; }
- (BOOL)hasPreciseScrollingDeltas { return YES; }
- (CGFloat)scrollingDeltaX { return self.pixels.x; }
- (CGFloat)scrollingDeltaY { return self.pixels.y; }
- (NSEventPhase)momentumPhase { return self.inertia ? NSEventPhaseChanged : NSEventPhaseNone; }
- (NSEventPhase)phase { return NSEventPhaseChanged; }
@end

static int sendInput(double x, double y, TestMagnify *event) {
    NSWindow *w = NSApp.keyWindow;
    if (!w) return 0;
    NSPoint location = NSMakePoint(x, NSMaxY(NSScreen.screens.firstObject.frame)-y);
    event.point = [w convertPointFromScreen:location];
    [NSApp sendEvent:event];
    return 1;
}

int sendPinch(double x, double y, double delta) {
    TestMagnify *event = [TestMagnify new];
    event.delta = delta;
    return sendInput(x, y, event);
}

int sendScroll(double x, double y, double dx, double dy, int inertia) {
    TestMagnify *event = [TestMagnify new];
    event.scroll = YES;
    event.pixels = NSMakePoint(dx, dy);
    event.inertia = inertia;
    return sendInput(x, y, event);
}
