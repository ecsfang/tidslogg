#!/bin/bash
systemctl --user stop tidslogg.service

vi ~/tidslogg.txt

systemctl --user start tidslogg.service

echo Done!
