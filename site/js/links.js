// Every outside address is built here: the data holds only names and ids.

const wikiTitle = (title) => encodeURIComponent(title.trim().replaceAll(' ', '_'));

/** @param {string} title of an article in the Russian Wikipedia */
export const articleUrl = (title) => `https://ru.wikipedia.org/wiki/${wikiTitle(title)}`;

/** Wikidata redirects to the Russian article, so the data needs no titles. */
export const linkedArticleUrl = (qid) => `https://www.wikidata.org/wiki/Special:GoToLinkedPage/ruwiki/${qid}`;

/**
 * @param {string} file name on Wikimedia Commons without "File:"
 * @param {120 | 250 | 330 | 500 | 960 | 1280} width Wikimedia may refuse to serve any other
 */
export const photoUrl = (file, width) => `https://commons.wikimedia.org/wiki/Special:FilePath/${encodeURIComponent(file)}?width=${width}`;

/** The page of a file, with its author and licence. */
export const commonsPageUrl = (file) => `https://commons.wikimedia.org/wiki/File:${wikiTitle(file)}`;
