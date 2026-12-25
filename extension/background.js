// The part of the extension that is always there. It only loads the parts that do the work.
import './core/desk.js';                           // saving and opening copies inside the browser, without any other program
import './site/crawl.js';                          // saving a whole site by itself, and the safety rules for all saving
import './local/local.js';                         // the same with the CEREBRO program on this computer
