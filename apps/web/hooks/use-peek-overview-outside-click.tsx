/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import type React from "react";
import { useEffect, useCallback, useRef } from "react";

/** The layer an open menu or dialog puts over the page. A press on it is a press on the page. */
const isPageLayer = (element: Element) =>
  element.matches('[role="presentation"]:empty') && getComputedStyle(element).position === "fixed";

/**
 * Closes the peek on a press outside it. Spread the result on the element of `ref`.
 *
 * Fork (see FORK.md row 346): menus and pickers opened from the peek are drawn in portals at the end of
 * the page, but React sends their events through the peek all the same. A press that came by here is
 * therefore not outside, whatever menu it is in, and the menu needs no attribute for that.
 */
const usePeekOverviewOutsideClickDetector = (
  ref: React.RefObject<HTMLElement | null>,
  callback: () => void,
  issueId: string,
  excludePreventionElementIds?: string[]
) => {
  const pressFromPeek = useRef<MouseEvent | undefined>(undefined);

  const handleClick = useCallback(
    (event: MouseEvent) => {
      // Icons are SVG elements, which are no HTMLElement.
      if (!(event.target instanceof Element)) return;
      if (pressFromPeek.current === event && !isPageLayer(event.target)) return;
      if (ref.current && !ref.current.contains(event.target)) {
        // check for the closest element with attribute name data-prevent-outside-click
        const preventOutsideClickElement = event.target.closest("[data-prevent-outside-click]");
        // if the closest element with attribute name data-prevent-outside-click is found
        if (preventOutsideClickElement) {
          // Check if this element's ID is in the exclusion list
          const elementId = preventOutsideClickElement.id;
          const shouldExcludePrevention =
            excludePreventionElementIds && elementId && excludePreventionElementIds.includes(elementId);

          if (!shouldExcludePrevention && !preventOutsideClickElement.contains(ref.current)) {
            // Only prevent the callback if the ref is NOT inside the same prevent-outside-click container.
            // This allows normal outside click detection for elements within the same container
            return;
          }
        }
        // check if the click target is the current issue element or its children
        let targetElement: Element | null = event.target;
        while (targetElement) {
          if (targetElement.id === `issue-${issueId}`) {
            // if the click target is the current issue element, return
            return;
          }
          targetElement = targetElement.parentElement;
        }
        const delayOutsideClickElement = event.target.closest("[data-delay-outside-click]");
        if (delayOutsideClickElement) {
          // if the click target is the closest element with attribute name data-delay-outside-click, delay the callback
          setTimeout(() => {
            callback();
          }, 0);
          return;
        }
        // else, call the callback immediately
        callback();
      }
    },
    [ref, callback, issueId, excludePreventionElementIds]
  );

  useEffect(() => {
    document.addEventListener("mousedown", handleClick);

    return () => {
      document.removeEventListener("mousedown", handleClick);
    };
  }, [handleClick]);

  // In the capture phase, so that no menu can keep it from coming by, and before the listener above.
  const onMouseDownCapture = (event: React.MouseEvent) => {
    pressFromPeek.current = event.nativeEvent;
  };
  return { onMouseDownCapture };
};

export default usePeekOverviewOutsideClickDetector;
