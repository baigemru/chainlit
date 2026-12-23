import type {
  AccountLayoutKind,
  ResolvedForm,
  ResolvedTab
} from '@/components/SchemaForm/resolve';

/**
 * The account as pages: one per `x-group`, in declaration order.
 *
 * A group is a page of the app, not a caption in a menu. How it is drawn is
 * the group's `x-layout` (read off its first section): `stack` puts every
 * section on one page as a card, `list` lists them on the left and opens one
 * on the right, `pages` makes each section a page of its own -- the sections
 * the left panel pins are such pages.
 */
export interface AccountPageGroup {
  group: string;
  layout: AccountLayoutKind;
  /** `x-place` of the group's first section: `panel` -- a left-panel row. */
  place?: 'panel';
  sections: ResolvedTab[];
}

export const accountGroups = (form: ResolvedForm): AccountPageGroup[] => {
  const groups: AccountPageGroup[] = [];
  for (const tab of form.tabs) {
    const label = tab.group ?? '';
    const last = groups[groups.length - 1];
    if (last && last.group === label) last.sections.push(tab);
    else
      groups.push({
        group: label,
        layout: tab.layout ?? 'stack',
        place: tab.place,
        sections: [tab]
      });
  }
  return groups;
};

/**
 * The page an address `/account/<section>` opens, and the section on it.
 *
 * An unknown or absent name, or one the application marked `x-soon`, opens
 * the first page: a link someone kept from before a rename still lands on
 * the account rather than on nothing.
 */
export const pageOf = (
  form: ResolvedForm,
  wanted: string | null | undefined
): { page: AccountPageGroup; section: ResolvedTab } | undefined => {
  const groups = accountGroups(form);
  for (const page of groups) {
    const section = page.sections.find(
      (tab) => tab.name === wanted && !tab.soon
    );
    if (section) return { page, section };
  }
  const page = groups[0];
  const section = page?.sections.find((tab) => !tab.soon);
  return page && section ? { page, section } : undefined;
};

/** The section a page opens on: its first one that is served. */
export const firstOpen = (page: AccountPageGroup) =>
  (page.sections.find((tab) => !tab.soon) ?? page.sections[0]).name;

/** Where a section lives: `/account/<name>`. */
export const sectionHref = (name: string) =>
  `/account/${encodeURIComponent(name)}`;

/**
 * The pages the avatar menu offers: every group that is a page of settings
 * (`stack`, `list`). A `pages` group is the left panel's to show.
 */
export const menuPages = (form: ResolvedForm) =>
  accountGroups(form).filter(
    (page) => page.layout !== 'pages' && page.place !== 'panel'
  );

/** The settings pages the left panel shows as rows (`x-place: "panel"`). */
export const panelPages = (form: ResolvedForm) =>
  accountGroups(form).filter(
    (page) => page.layout !== 'pages' && page.place === 'panel'
  );
