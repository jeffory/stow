#include "stow_mac.h"
#include "stow_net.h"

#import <AppKit/AppKit.h>
#import <objc/runtime.h>

/* pkg/ui owns the NSWindow, so a transparent overlay view registers for drags. It returns nil
 * from hitTest:, which leaves every click, scroll and cursor to the views underneath. */
static int32_t g_kind;
static NSPoint g_at;
static NSMutableData *g_paths;

@interface StowDropView : NSView
@end

@implementation StowDropView
- (NSView *)hitTest:(NSPoint)p { (void)p; return nil; }
- (BOOL)isFlipped { return YES; }

- (NSDragOperation)track:(id<NSDraggingInfo>)info {
    if (info.draggingSource != nil) return NSDragOperationNone;
    g_at = [self convertPoint:info.draggingLocation fromView:nil];
    g_kind = 1;
    stow_wake();
    return NSDragOperationCopy;
}
- (NSDragOperation)draggingEntered:(id<NSDraggingInfo>)info { return [self track:info]; }
- (NSDragOperation)draggingUpdated:(id<NSDraggingInfo>)info { return [self track:info]; }
- (void)draggingExited:(id<NSDraggingInfo>)info { (void)info; g_kind = 2; stow_wake(); }

- (BOOL)performDragOperation:(id<NSDraggingInfo>)info {
    NSArray<NSURL *> *urls = [info.draggingPasteboard readObjectsForClasses:@[ NSURL.class ]
        options:@{ NSPasteboardURLReadingFileURLsOnlyKey : @YES }];
    if (urls.count == 0) return NO;
    g_paths = [NSMutableData data];
    for (NSURL *u in urls) {
        const char *p = u.path.fileSystemRepresentation;
        [g_paths appendBytes:p length:strlen(p) + 1];
    }
    g_at = [self convertPoint:info.draggingLocation fromView:nil];
    g_kind = 3;
    stow_wake();
    [NSApp activateIgnoringOtherApps:YES];
    return YES;
}
@end

int32_t stow_drop_install(void) {
    for (NSWindow *w in NSApp.windows) {
        if (!(w.styleMask & NSWindowStyleMaskTitled) || !w.contentView) continue;
        NSView *root = w.contentView;
        for (NSView *v in root.subviews)
            if ([v isKindOfClass:StowDropView.class]) return 1;
        StowDropView *v = [[StowDropView alloc] initWithFrame:root.bounds];
        v.autoresizingMask = NSViewWidthSizable | NSViewHeightSizable;
        [v registerForDraggedTypes:@[ NSPasteboardTypeFileURL ]];
        [root addSubview:v positioned:NSWindowAbove relativeTo:nil];
        return 1;
    }
    return 0;
}

static bool is_ours(NSWindow *w) {
    for (NSView *v in w.contentView.subviews)
        if ([v isKindOfClass:StowDropView.class]) return true;
    return false;
}

/* pkg/ui covers the title bar with its own view, and AppKit then takes every press there for the
 * start of a window drag. So the second press is taken out before AppKit sees it. */
void stow_title_install(float height) {
    static id monitor;
    static bool taken;
    if (monitor) return;
    NSEventMask mask = NSEventMaskLeftMouseDown | NSEventMaskLeftMouseUp;
    monitor = [NSEvent addLocalMonitorForEventsMatchingMask:mask handler:^NSEvent *(NSEvent *e) {
        if (e.type == NSEventTypeLeftMouseUp) {
            bool drop = taken;
            taken = false;
            return drop ? nil : e;
        }
        taken = false;
        NSWindow *w = e.window;
        if (e.clickCount != 2 || !w || !is_ours(w) || (w.styleMask & NSWindowStyleMaskFullScreen)) return e;
        NSPoint p = e.locationInWindow;
        if (p.y < NSHeight(w.contentView.bounds) - height) return e;
        /* The close, minimize and zoom buttons lie in the strip too. */
        if ([[w.contentView.superview hitTest:p] isKindOfClass:NSControl.class]) return e;
        taken = true;
        NSString *wish = [NSUserDefaults.standardUserDefaults stringForKey:@"AppleActionOnDoubleClick"];
        if ([wish isEqualToString:@"Minimize"]) [w performMiniaturize:nil];
        else if (![wish isEqualToString:@"None"]) [w performZoom:nil];
        return nil;
    }];
}

int32_t stow_drop_poll(float *x, float *y) {
    int32_t kind = g_kind;
    *x = (float)g_at.x;
    *y = (float)g_at.y;
    g_kind = 0;
    return kind;
}

uint64_t stow_drop_paths(uint8_t *out, size_t cap) {
    size_t n = g_paths.length;
    if (cap < n || n == 0) return n;
    memcpy(out, g_paths.bytes, n);
    g_paths = nil;
    return n;
}

int32_t stow_trash(const uint8_t *path, size_t n) {
    @autoreleasepool {
        NSString *s = [[NSString alloc] initWithBytes:path length:n encoding:NSUTF8StringEncoding];
        if (!s) return 0;
        return [NSFileManager.defaultManager trashItemAtURL:[NSURL fileURLWithPath:s] resultingItemURL:nil error:nil] ? 1 : 0;
    }
}

void stow_attention(void) { [NSApp requestUserAttention:NSInformationalRequest]; }
