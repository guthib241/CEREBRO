// What the screens say about taking a copy away. Plain sentences, ready to be shown as they are.
export const WORDS = {
  title: 'Take this copy with you',
  simple: {
    button: 'Download as a folder',
    what: 'A ZIP file in your Downloads folder. Unpack it, then double-click "index.html". It opens in any browser, on any computer, without the internet and without CEREBRO.',
    good: 'Good for reading, printing and keeping. Tabs, parts that fold out, "load more" and slides work when CEREBRO could try them out.',
    not: 'The site\'s own programs do not run in it: search boxes, forms and games do nothing.',
    working: 'CEREBRO opens a window and goes through every saved page in it. Leave that window alone until it closes by itself. Meanwhile the browser says that CEREBRO is "debugging" it. That is normal: it is how CEREBRO shows the saved pages. Nothing is asked of the real site.',
  },
  full: {
    button: 'Save the full copy as one file',
    what: 'One file whose name ends in ".cerebro", in your Downloads folder. Open it with CEREBRO on another computer, and the site works there as it does here.',
    good: 'Good for moving a copy to another computer, and for a safety copy.',
    not: 'It opens only with CEREBRO.',
  },
  open: {
    button: 'Open a copy from a file',
    what: 'Choose a file whose name ends in ".cerebro".',
    warning: 'Only open files from people you trust.',
  },
  // Show this before either download.
  warning: 'Your passwords and your sign-in are not in the file. But the saved pages look as they did when you were signed in, so your own name, email address or messages can be on them. Think of that before you give the file to somebody.',
  leftOut: n => n === 1 ? 'One file was left out, because a sign-in value could not be taken out of it.' : `${n} files were left out, because a sign-in value could not be taken out of them.`,
  damaged: n => n === 1 ? 'One file in this copy was damaged and is missing now.' : `${n} files in this copy were damaged and are missing now.`,
};
