import { closeLayer, layerSection, openLayer } from '@/lib/accountLayer';
import { useCallback } from 'react';
import {
  type NavigateOptions,
  type To,
  useLocation,
  useNavigate
} from 'react-router-dom';

/**
 * The account layer at the current address: which section it has open
 * (undefined -- closed, `''` -- the first page), and the moves on it.
 *
 * `link(section)` is what a `<Link>` needs to open it without a function
 * call: the target, plus `replace`/`state` (see `openLayer`).
 */
export const useAccountLayer = () => {
  const location = useLocation();
  const navigate = useNavigate();
  const section = layerSection(location.hash);

  const open = useCallback(
    (name?: string | null) => {
      const { to, options } = openLayer(location, name);
      navigate(to, options);
    },
    [location, navigate]
  );

  const close = useCallback(() => {
    const move = closeLayer(location);
    if ('delta' in move) navigate(move.delta);
    else navigate(move.to, move.options);
  }, [location, navigate]);

  const link = useCallback(
    (name?: string | null): { to: To } & NavigateOptions => {
      const { to, options } = openLayer(location, name);
      return { to, ...options };
    },
    [location]
  );

  return { section, isOpen: section !== undefined, open, close, link };
};
