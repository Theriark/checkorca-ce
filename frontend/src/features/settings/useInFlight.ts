/** A request in flight inside a dialog form: `busy` for the form, the same
 *  flag passed up so the dialog cannot be closed meanwhile, and `alive()`,
 *  false once the form is gone (closed or the page left), so an answer that
 *  arrives later is dropped and never lands in state. */
import { useCallback, useEffect, useRef, useState } from 'react';

export function useInFlight(onBusyChange: (busy: boolean) => void) {
  const [busy, setBusyState] = useState(false);
  const mounted = useRef(true);
  useEffect(() => {
    mounted.current = true;
    return () => {
      mounted.current = false;
      onBusyChange(false);
    };
  }, [onBusyChange]);
  const setBusy = useCallback(
    (value: boolean) => {
      if (!mounted.current) {
        return;
      }
      setBusyState(value);
      onBusyChange(value);
    },
    [onBusyChange],
  );
  const alive = useCallback(() => mounted.current, []);
  return { busy, setBusy, alive };
}
