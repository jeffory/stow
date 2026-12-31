/* Plays a Finder drag through the drop view with a real window and pasteboard. Build and run:
 *   clang -fobjc-arc -Inative -framework AppKit tools/finder_drop_test.m native/stow_mac.m native/stow_net.c -o /tmp/drop && /tmp/drop */
#import <AppKit/AppKit.h>
#include "stow_mac.h"

@interface FakeDrag : NSObject
@property NSPasteboard *draggingPasteboard;
@property NSPoint draggingLocation;
@property id draggingSource;
@end
@implementation FakeDrag
@end

#define CHECK(x) do { if (!(x)) { fprintf(stderr, "failed, line %d: %s\n", __LINE__, #x); return 1; } } while (0)

int main(void) {
    @autoreleasepool {
        [NSApplication sharedApplication];
        CHECK(stow_drop_install() == 0);
        NSWindow *w = [[NSWindow alloc] initWithContentRect:NSMakeRect(0, 0, 600, 400)
            styleMask:NSWindowStyleMaskTitled backing:NSBackingStoreBuffered defer:NO];
        CHECK(stow_drop_install() == 1 && stow_drop_install() == 1);
        CHECK(w.contentView.subviews.count == 1);
        NSView *v = w.contentView.subviews[0];
        CHECK([v hitTest:NSMakePoint(10, 10)] == nil);
        CHECK([v.registeredDraggedTypes containsObject:NSPasteboardTypeFileURL]);

        FakeDrag *drag = [FakeDrag new];
        drag.draggingPasteboard = [NSPasteboard pasteboardWithUniqueName];
        [drag.draggingPasteboard writeObjects:@[ [NSURL fileURLWithPath:@"/tmp/naïve café.txt"], [NSURL fileURLWithPath:@"/usr/bin"] ]];
        drag.draggingLocation = NSMakePoint(100, 300);
        id<NSDraggingDestination> target = (id)v;
        float x = 0, y = 0;
        CHECK([target draggingEntered:(id)drag] == NSDragOperationCopy);
        CHECK(stow_drop_poll(&x, &y) == 1 && x == 100 && y == 100);
        CHECK(stow_drop_poll(&x, &y) == 0);
        [target draggingExited:(id)drag];
        CHECK(stow_drop_poll(&x, &y) == 2);
        CHECK([target performDragOperation:(id)drag]);
        CHECK(stow_drop_poll(&x, &y) == 3);
        uint8_t buf[256];
        uint64_t n = stow_drop_paths(NULL, 0);
        CHECK(n > 0 && n < sizeof buf && stow_drop_paths(buf, sizeof buf) == n);
        CHECK(strcmp((char *)buf + strlen((char *)buf) + 1, "/usr/bin") == 0);
        CHECK(strncmp((char *)buf, "/tmp/nai", 8) == 0 || strncmp((char *)buf, "/tmp/naï", 9) == 0);
        [drag.draggingPasteboard releaseGlobally];
        puts("ok");
    }
    return 0;
}
