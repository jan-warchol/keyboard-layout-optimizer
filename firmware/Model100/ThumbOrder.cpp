#include "ThumbOrder.h"

#include "kaleidoscope/Runtime.h"
#include "kaleidoscope/keyswitch_state.h"

namespace kaleidoscope {
namespace plugin {

// A fresh event (new id, key looked up on the layers active now) that this
// plugin lets through.
void ThumbOrder::replay(KeyAddr addr, uint8_t state) {
  replaying_ = true;
  Runtime.handleKeyswitchEvent(KeyEvent::next(addr, state));
  replaying_ = false;
}

EventHandlerResult ThumbOrder::onKeyswitchEvent(KeyEvent &event) {
  if (replaying_)
    return EventHandlerResult::OK;

  if (waiting_) {
    if (event.addr == space_addr_) {
      // Space released inside the window: press and release now.
      waiting_ = false;
      replay(space_addr_, space_state_);
      replay(space_addr_, event.state);
      return EventHandlerResult::ABORT;
    }
    if (!keyToggledOn(event.state))
      return EventHandlerResult::OK;  // another key released: keep waiting
    waiting_ = false;
    if (event.key == first_key) {
      // The layer key first, then Space looked up on the new layer.
      replay(event.addr, event.state);
      replay(space_addr_, space_state_);
      return EventHandlerResult::ABORT;
    }
    // Any other key: Space first, then this key as it is.
    replay(space_addr_, space_state_);
    return EventHandlerResult::OK;
  }

  if (keyToggledOn(event.state) && event.key == Key_Spacebar) {
    waiting_     = true;
    space_addr_  = event.addr;
    space_state_ = event.state;
    start_       = Runtime.millisAtCycleStart();
    return EventHandlerResult::ABORT;
  }
  return EventHandlerResult::OK;
}

EventHandlerResult ThumbOrder::afterEachCycle() {
  if (waiting_ && Runtime.hasTimeExpired(start_, window)) {
    waiting_ = false;
    replay(space_addr_, space_state_);
  }
  return EventHandlerResult::OK;
}

}  // namespace plugin
}  // namespace kaleidoscope

kaleidoscope::plugin::ThumbOrder ThumbOrder;
