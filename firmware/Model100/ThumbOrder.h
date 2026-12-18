/* ThumbOrder: near-simultaneous thumb presses handled in a fixed order.
 *
 * keyboard-layout-optimizer, 2026-12-10. Problem: the Polish one-shot comes
 * from the layer key (OSL(1)) and then Space, which is OSL(2) on layer 1.
 * Pressed together, Space often goes down a few ms first and types a space.
 *
 * Fix: a Space press (Key_Spacebar on the active layer) waits up to
 * `window` ms. If the layer key goes down in that time, the layer key is
 * handled first and Space after it, looked up again: on layer 1 it is
 * OSL(2), exactly what layer key -> Space already does. Any other key press,
 * the release of Space or the end of the window sends Space as it is,
 * before that key. No keys are replaced, so one-shots and layers behave as
 * without the plugin. Releases of other keys (a letter still held from
 * before) don't end the wait.
 *
 * Later: the palm key and other thumbs (see docs/design-principles.md).
 */
#pragma once

#include "kaleidoscope/KeyAddr.h"
#include "kaleidoscope/KeyEvent.h"
#include "kaleidoscope/event_handler_result.h"
#include "kaleidoscope/key_defs.h"
#include "kaleidoscope/plugin.h"

namespace kaleidoscope {
namespace plugin {

class ThumbOrder : public kaleidoscope::Plugin {
 public:
  EventHandlerResult onKeyswitchEvent(KeyEvent &event);
  EventHandlerResult afterEachCycle();

  Key first_key = Key_NoKey;  // handled before a waiting Space: the layer key
  uint8_t window = 50;        // ms

 private:
  bool waiting_   = false;
  bool replaying_ = false;
  KeyAddr space_addr_;
  uint8_t space_state_;
  uint16_t start_;

  void replay(KeyAddr addr, uint8_t state);
};

}  // namespace plugin
}  // namespace kaleidoscope

extern kaleidoscope::plugin::ThumbOrder ThumbOrder;
