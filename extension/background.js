// The part of the extension that is always there. It only loads the parts that do the work.
import './core/desk.js';                           // saving and opening copies inside the browser, without any other program
import './local/local.js';                         // the same with the CEREBRO program on this computer
import './ui/background.js';                      // the button in the browser's bar, and a small picture of every copy
