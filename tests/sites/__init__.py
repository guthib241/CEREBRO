"""Made-up websites, one for each thing that makes a site hard to copy.

  python tests/sites/server.py --port 18320        serve them all and print how to reach them
  python tests/anysite_check.py --sites-only       check the sites and their answer sheets

What each file is for:
  base.py      what every site is built from: routes, hit counters, pictures, PDFs, packs
  server.py    the one small server that answers for every made-up host name, and its control pages
  walk.py      follows an answer sheet like a person would, on the live site or on a copy of it
  s01_...py    the sites themselves, each with its answer sheet at the bottom
  sheets/      the answer sheets as JSON (written by: python tests/sites/server.py --write-sheets)
  media/       two tiny videos: one plain file and one cut into pieces (HLS)
"""
