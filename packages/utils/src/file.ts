/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

// plane imports
import { API_BASE_URL } from "@plane/constants";

/**
 * @description combine the file path with the base URL
 * @param {string} path
 * @returns {string} final URL with the base URL
 */
export const getFileURL = (path: string): string | undefined => {
  if (!path) return undefined;
  const isValidURL = path.startsWith("http");
  if (isValidURL) return path;
  return `${API_BASE_URL}${path}`;
};

/**
 * @description this function returns the assetId from the asset source
 * @param {string} src
 * @returns {string} the asset key, or "" when src holds no valid key
 */
export const getAssetIdFromUrl = (src: string): string => {
  // The key is read from an editor image src, which is stored document content, and is placed in an
  // API path, so it must be one plain path segment of an http(s) URL.
  const dotSegment = /^(?:\.|%2e){1,2}$/i;
  // the path as written, before URL parsing resolves it
  const rawPath = src.split(/[?#]/, 1)[0];
  // URL parsing turns a backslash into a separator and drops tabs and line breaks
  if (/[\\\t\n\r]/.test(rawPath)) return "";
  // dot segments, plain or percent-encoded, would move the key to another segment
  if (rawPath.split("/").some((segment) => dotSegment.test(segment))) return "";
  let url: URL;
  try {
    // the base lets a relative source (an asset path or id) parse
    url = new URL(src, "http://localhost");
  } catch {
    return "";
  }
  if (url.protocol !== "http:" && url.protocol !== "https:") return "";
  // the query string and hash are not part of the path; a trailing slash is dropped (legacy URLs end in /<key>/)
  const assetKey = url.pathname.replace(/\/$/, "").split("/").pop() ?? "";
  // an encoded separator could be decoded into a path separator
  if (!assetKey || dotSegment.test(assetKey) || /%2f|%5c/i.test(assetKey)) return "";
  return assetKey;
};

/**
 * @description encode image via URL to base64
 * @param {string} url
 * @returns
 */
export const getBase64Image = async (url: string): Promise<string> => {
  if (!url || typeof url !== "string") {
    throw new Error("Invalid URL provided");
  }

  if (!URL.canParse(url)) {
    throw new Error("Invalid URL format");
  }

  const response = await fetch(url);
  // check if the response is OK
  if (!response.ok) {
    throw new Error(`Failed to fetch image: ${response.statusText}`);
  }

  const blob = await response.blob();
  return new Promise((resolve, reject) => {
    const reader = new FileReader();

    reader.onloadend = () => {
      if (reader.result) {
        resolve(reader.result as string);
      } else {
        reject(new Error("Failed to convert image to base64."));
      }
    };

    reader.addEventListener("error", () => {
      reject(new Error("Failed to read the image file."));
    });

    reader.readAsDataURL(blob);
  });
};

/**
 * @description downloads a CSV file
 * @param {Array<Array<string>> | { [key: string]: string }} data - The data to be exported to CSV
 * @param {string} name - The name of the file to be downloaded
 */
export const csvDownload = (data: Array<Array<string>> | { [key: string]: string }, name: string) => {
  const rows = Array.isArray(data) ? [...data] : [Object.keys(data), Object.values(data)];

  const csvContent = "data:text/csv;charset=utf-8," + rows.map((e) => e.join(",")).join("\n");
  const encodedUri = encodeURI(csvContent);

  const link = document.createElement("a");
  link.href = encodedUri;
  link.download = `${name}.csv`;

  document.body.appendChild(link);
  link.click();
  document.body.removeChild(link);
};
