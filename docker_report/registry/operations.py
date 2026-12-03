#!/usr/bin/env python3
# docker-report
# Copyright (C) 2019 Giuseppe Lavagetto
#
# This program is free software: you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation, either version 3 of the License, or
# (at your option) any later version.
#
# This program is distributed in the hope that it will be useful,
# but WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
# GNU General Public License for more details.
#
# You should have received a copy of the GNU General Public License
# along with this program.  If not, see <http://www.gnu.org/licenses/>.
import concurrent.futures
from enum import Enum
from functools import partial
from typing import NamedTuple

import requests

from docker_report.registry import Registry


class Status(Enum):
    success = 0
    not_found = 1
    failed = 2


class Result(NamedTuple):
    status: Status
    tag: str


MAX_WORKERS = 8  # idk


class DeleteResult(NamedTuple):
    succeeded: list[str]
    failed: list[str]
    not_found: list[str]


class RegistryOperations(Registry):
    """Class executing most common registry operations."""

    def _image_digest(self, name: str, tag: str) -> str:
        """Given an image name and tag, it returns the sha256 digest"""
        resp = self._request("/v2/{}/manifests/{}".format(name, tag), method="HEAD", use_v2=True)
        return resp.headers.get("Docker-Content-Digest", "")

    def delete_images(
        self,
        name: str,
        tags: list[str],
        max_workers: int = MAX_WORKERS,
    ) -> DeleteResult:
        """Delete the supplied tag images/manifests in parallel

        Returns succeeded, failed, and not_found tasks
        """
        ex = concurrent.futures.ThreadPoolExecutor(max_workers)

        success = []
        failed = []
        not_found = []
        # let's find all the tags corresponding to the glob
        for res in ex.map(partial(self._delete_tag, name), tags):
            match res.status:
                case Status.failed:
                    failed.append(res.tag)
                case Status.not_found:
                    not_found.append(res.tag)
                case Status.success:
                    success.append(res.tag)
        return DeleteResult(tags, failed, not_found)

    def _delete_tag(self, name: str, tag: str) -> Result:
        try:
            self.logger.debug("Deleting {}:{}".format(name, tag))
            digest = self._image_digest(name, tag)
            delete_url = "/v2/{}/manifests/{}".format(name, digest)
            self._request(delete_url, method="DELETE", use_v2=True)
        except requests.RequestException as e:
            if e.response is not None and e.response.status_code == 404:
                return Result(Status.not_found, tag)
            else:
                self.logger.exception("Error deleting the image %s:%s from the registry", name, tag)
                return Result(Status.failed, tag)
        return Result(Status.success, tag)
