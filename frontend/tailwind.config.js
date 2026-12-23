/** @type {import('tailwindcss').Config} */
import animate from 'tailwindcss-animate';

export default {
  darkMode: ['class'],
  content: ['./index.html', './src/**/*.{ts,tsx,js,jsx}'],
  theme: {
    extend: {
      // The theme's own families, not Tailwind's stacks: a host that sets
      // --font-sans / --font-mono in public/theme.json would otherwise get
      // its body text in its font and every `font-mono` label in Menlo.
      fontFamily: {
        sans: ['var(--font-sans)'],
        mono: ['var(--font-mono)'],
        // Headings of the app's own pages; a theme without it keeps the body face.
        heading: ['var(--font-heading, var(--font-sans))']
      },
      borderRadius: {
        lg: 'var(--radius)',
        md: 'calc(var(--radius) - 2px)',
        sm: 'calc(var(--radius) - 4px)'
      },
      colors: {
        background: 'hsl(var(--background))',
        foreground: 'hsl(var(--foreground))',
        panel: 'hsl(var(--panel))',
        card: {
          DEFAULT: 'hsl(var(--card))',
          foreground: 'hsl(var(--card-foreground))'
        },
        popover: {
          DEFAULT: 'hsl(var(--popover))',
          foreground: 'hsl(var(--popover-foreground))'
        },
        primary: {
          DEFAULT: 'hsl(var(--primary))',
          foreground: 'hsl(var(--primary-foreground))'
        },
        secondary: {
          DEFAULT: 'hsl(var(--secondary))',
          foreground: 'hsl(var(--secondary-foreground))'
        },
        muted: {
          DEFAULT: 'hsl(var(--muted))',
          foreground: 'hsl(var(--muted-foreground))'
        },
        accent: {
          DEFAULT: 'hsl(var(--accent))',
          foreground: 'hsl(var(--accent-foreground))'
        },
        destructive: {
          DEFAULT: 'hsl(var(--destructive))',
          foreground: 'hsl(var(--destructive-foreground))'
        },
        border: 'hsl(var(--border))',
        input: 'hsl(var(--input))',
        control: 'hsl(var(--control-border))',
        ring: 'hsl(var(--ring))',
        chart: {
          1: 'hsl(var(--chart-1))',
          2: 'hsl(var(--chart-2))',
          3: 'hsl(var(--chart-3))',
          4: 'hsl(var(--chart-4))',
          5: 'hsl(var(--chart-5))'
        },
        sidebar: {
          DEFAULT: 'hsl(var(--sidebar-background))',
          foreground: 'hsl(var(--sidebar-foreground))',
          primary: 'hsl(var(--sidebar-primary))',
          'primary-foreground': 'hsl(var(--sidebar-primary-foreground))',
          accent: 'hsl(var(--sidebar-accent))',
          'accent-foreground': 'hsl(var(--sidebar-accent-foreground))',
          border: 'hsl(var(--sidebar-border))',
          ring: 'hsl(var(--sidebar-ring))'
        },
        command: '#0066FF',
        // A fact and an estimate, the two states panda's elements tell apart
        // besides `destructive`. The fallback keeps the class meaningful on a
        // host whose theme never defines the variable.
        success: 'hsl(var(--success, 158 64% 32%) / <alpha-value>)',
        warning: 'hsl(var(--warning, 38 92% 40%) / <alpha-value>)',
        // The accent text colour (links, prices, "open"), lighter than the
        // filled primary on a dark page; a theme without it reuses primary.
        brand: 'hsl(var(--brand, var(--primary)) / <alpha-value>)'
      },
      keyframes: {
        'accordion-down': {
          from: {
            height: '0'
          },
          to: {
            height: 'var(--radix-accordion-content-height)'
          }
        },
        'accordion-up': {
          from: {
            height: 'var(--radix-accordion-content-height)'
          },
          to: {
            height: '0'
          }
        },
        'bounce-subtle': {
          '0%, 100%': { transform: 'translateY(0) scale(1)' },
          '50%': { transform: 'translateY(-2px) scale(1.05)' }
        },
        'command-shift': {
          '0%': { transform: 'translateX(-10px)', opacity: '0.8' },
          '50%': { transform: 'translateX(5px)' },
          '100%': { transform: 'translateX(0)', opacity: '1' }
        },
        'slide-up': {
          '0%': {
            opacity: '0',
            transform: 'translateY(10px) scale(0.95)'
          },
          '100%': {
            opacity: '1',
            transform: 'translateY(0) scale(1)'
          }
        },
        'expand-width': {
          '0%': { width: '0' },
          '100%': { width: '30%' }
        },
        // The side panel's handle: one flash of the accent, glow and tint,
        // run three times by `animate-handle-flash`. Ends where it started,
        // so what stays after the third is the handle's own "hot" look.
        'handle-flash': {
          '0%, 100%': {
            boxShadow: '0 0 0 0 transparent',
            backgroundColor: 'hsl(var(--card))'
          },
          '45%': {
            boxShadow: '0 0 14px 2px hsl(var(--primary) / 0.45)',
            backgroundColor: 'hsl(var(--primary) / 0.17)'
          }
        },
        // The address chip over the composer, when the active topic changes
        // -- by the user's tap or by the agent. Three runs of 0.6 s
        // (`animate-chip-flash`), 1.8 s in all: long enough to be seen from
        // the corner of the eye, short enough not to compete with the
        // answer. Starts and ends transparent, so what stays is the chip.
        'chip-flash': {
          '0%, 100%': {
            boxShadow: '0 0 0 0 transparent',
            backgroundColor: 'transparent'
          },
          '50%': {
            boxShadow:
              '0 0 0 3px hsl(var(--primary) / 0.35), 0 0 14px 2px hsl(var(--primary) / 0.45)',
            backgroundColor: 'hsl(var(--primary) / 0.35)'
          }
        }
      },
      animation: {
        'accordion-down': 'accordion-down 0.2s ease-out',
        'accordion-up': 'accordion-up 0.2s ease-out',
        'bounce-subtle': 'bounce-subtle 0.3s cubic-bezier(0.34, 1.56, 0.64, 1)',
        'command-shift': 'command-shift 0.3s cubic-bezier(0.34, 1.56, 0.64, 1)',
        'slide-up': 'slide-up 0.2s cubic-bezier(0.34, 1.56, 0.64, 1)',
        'expand-width': 'expand-width 0.3s cubic-bezier(0.34, 1.56, 0.64, 1)',
        'handle-flash': 'handle-flash 1.2s ease-in-out 3',
        'chip-flash': 'chip-flash 0.6s ease-in-out 3'
      },
      transitionProperty: {
        'width-padding': 'width, padding'
      }
    }
  },
  safelist: [
    {
      pattern:
        /^(filter-none|blur(?:-\w+)?|brightness-\d+|contrast-\d+|grayscale(?:-\d+)?|hue-rotate-\d+|-hue-rotate-\d+|invert(?:-\d+)?|saturate-\d+|sepia(?:-\d+)?)$/
    },
    // Custom elements (`public/elements/*.jsx`) are compiled in the browser
    // against this stylesheet, so a utility they use exists only if the
    // application happens to use it too. The layout, spacing and type
    // utilities below are kept regardless: a host's card must not lose its
    // grid because a feature that used `grid-cols-2` was deleted here.
    {
      pattern:
        /^(grid-cols-(?:[1-9]|1[0-2])|col-span-(?:[1-9]|1[0-2])|gap(?:-[xy])?-(?:0|0\.5|1|1\.5|2|2\.5|3|3\.5|4|5|6|8)|-?[mp][trblxy]?-(?:0|0\.5|1|1\.5|2|2\.5|3|3\.5|4|5|6|8|10|12|auto)|space-[xy]-(?:0|0\.5|1|1\.5|2|3|4)|[hw]-(?:0|0\.5|1|1\.5|2|3|4|5|6|8|10|12|16|20|24|32|40|48|64|full|auto|fit|screen)|(?:min|max)-w-(?:0|full|xs|sm|md|lg|xl|2xl|none|fit)|tracking-(?:tighter|tight|normal|wide|wider|widest)|leading-(?:none|tight|snug|normal|relaxed|loose)|font-(?:thin|light|normal|medium|semibold|bold|mono|sans)|(?:uppercase|lowercase|capitalize|normal-case)|border(?:-[trbl]|-[xy])?(?:-(?:0|2|4|8))?|text-(?:xs|sm|base|lg|xl|2xl|left|center|right)|rounded(?:-[tblr]|-[tb][lr])?(?:-(?:none|sm|md|lg|xl|2xl|full))?|(?:items|self)-(?:start|end|center|stretch|baseline)|justify-(?:start|end|center|between|around|evenly)|flex-(?:row|col|wrap|nowrap|1|auto|none|shrink-0|grow)|(?:shrink|grow)(?:-0)?|line-clamp-[1-6]|truncate|whitespace-(?:nowrap|pre-wrap|normal)|overflow-(?:hidden|auto|x-auto|y-auto))$/
    },
    // The rest of what a row with a thumbnail and a table of numbers needs.
    // `divide-*` draws the rules between rows without a border on each one;
    // `object-*` keeps a photo of unknown aspect inside its box;
    // `tabular-nums` is what makes a column of prices line up; `sticky` plus
    // an inset and a `z-*` is how a table header survives a scroll inside a
    // panel. None of these appear in the app's own source, so none of them
    // would exist for a host element without this. The border styles join
    // them: a host draws its chips dashed, and `border-dashed` exists today
    // only because `CollapsedTranscript` happens to use it. `cursor-*` and
    // `select-none` are here for the same reason: a host's clickable chip
    // kept its pointer only while some app component used the class.
    {
      pattern:
        /^(cursor-(?:pointer|default|not-allowed|wait|progress)|select-none|border-(?:solid|dashed|dotted)|hidden|inline|block|inline-block|flex|inline-flex|grid|inline-grid|static|relative|absolute|fixed|sticky|(?:top|right|bottom|left|inset|inset-x|inset-y)-(?:0|auto)|z-(?:0|10|20|30|40|50|auto)|divide-[xy](?:-(?:0|2|4|8|reverse))?|object-(?:contain|cover|fill|none|scale-down|center|top|bottom|left|right)|tabular-nums|line-through|underline|no-underline|align-(?:top|middle|bottom|baseline))$/
    },
    // A host card's busy and selected states, and a full-width row in its
    // grid. `animate-spin` is what turns lucide's `LoaderCircle` into a
    // loader on a button that is waiting for its action; `ring-*` and
    // `outline-primary` mark the row a host has picked without moving its
    // layout the way a thicker border would; `aspect-square` keeps a photo
    // box square whatever the photo is.
    {
      pattern:
        /^(animate-spin|[hw]-px|aspect-(?:square|video|auto)|col-span-full|ring(?:-(?:0|1|2|4))?|ring-(?:primary|border|foreground|destructive)(?:\/(?:20|40|60|70))?|ring-offset-(?:0|1|2)|outline-(?:none|primary)|size-(?:1|1\.5|2|3|4|5|6|8|10|12|16|20|24|32))$/
    },
    // Arbitrary values cannot come from a pattern -- Tailwind matches those
    // against the classes the theme generates, and `[120px]` is not one of
    // them -- so the photo-beside-text card is spelled out. There is no
    // `w-30` in Tailwind 3's scale (it jumps from 28 to 32); 120px is
    // `w-[120px]`.
    'grid-cols-[120px_minmax(0,1fr)]',
    'grid-cols-[180px_minmax(0,1fr)]',
    'w-[120px]',
    'h-[120px]',
    'size-[120px]',
    'w-[180px]',
    'h-[180px]',
    'size-[180px]',
    // The mockup's own type scale and the pill's padding, which sit between
    // Tailwind's steps (`text-xs` is 12px, `py-0.5` is 2px).
    'text-[10px]',
    'text-[11px]',
    'text-[13px]',
    'text-[15px]',
    'py-[3px]',
    'rounded-[7px]',
    // The filter chip of the mockup (.mchip: 11.5px, padding 2px 9px) and
    // the soft primary line a chosen card or chip is framed by.
    'text-[11.5px]',
    'px-[9px]',
    'py-[2px]',
    'border-primary/45',
    'bg-primary/5',
    'bg-card',
    'bg-transparent',
    'transition-colors',
    // The live dot of a running research and the fact / partial colours of
    // its block (panda RunProgress, SupplierRows).
    'animate-pulse',
    // The side panel's own surface, which an offer plaque in the feed sits
    // on (panda ResearchShortlist), and the height of a PDF page previewed
    // inside a panel tab (panda ResearchReport).
    'bg-panel',
    'h-[60vh]',
    {
      pattern: /^(?:text|bg|border)-(?:success|warning)(?:\/(?:10|15|20|40))?$/
    },
    { pattern: /^bg-primary\/10$/, variants: ['dark'] },
    // A card casts a shadow only on a light page; in the dark one it reads
    // as a smudge. `dark:` cannot be a plain string entry, hence the pattern.
    { pattern: /^shadow-(?:none|sm)$/, variants: ['dark'] },
    // The same layout vocabulary at the two breakpoints a host element can
    // actually design for. Deliberately a subset of the group above: every
    // pattern listed here ships three times, and a phone layout needs the
    // things that reflow, not the whole utility surface.
    {
      pattern:
        /^(grid-cols-(?:[1-9]|1[0-2])|col-span-(?:[1-9]|1[0-2])|gap(?:-[xy])?-(?:0|1|2|3|4|5|6|8)|-?[mp][trblxy]?-(?:0|1|2|3|4|5|6|8)|[hw]-(?:0|4|6|8|10|12|16|20|24|32|40|48|64|full|auto|fit)|(?:min|max)-w-(?:0|full|xs|sm|md|lg|xl|none|fit)|text-(?:xs|sm|base|lg|xl|2xl|left|center|right)|(?:items|self)-(?:start|end|center|stretch|baseline)|justify-(?:start|end|center|between|around|evenly)|flex-(?:row|col|wrap|nowrap|1|auto|none)|hidden|block|inline-block|flex|inline-flex|grid|truncate|line-clamp-[1-6])$/,
      variants: ['sm', 'md']
    },
    // The neutral vocabulary of panda's affordance rules: a chosen card,
    // chip or row is framed in the text colour and filled with --accent, a
    // control is outlined with --control-border; the accent colour is left
    // to the one main action of a screen.
    {
      pattern:
        /^(opacity-(?:0|10|20|30|40|50|60|70|80|90|100)|(?:border|text|bg)-(?:primary|muted|accent|destructive|secondary|foreground|control)(?:-foreground)?(?:\/(?:10|20|30|40|50|60|70|80|90))?)$/,
      variants: ['hover', 'disabled']
    }
  ],
  plugins: [animate]
};
